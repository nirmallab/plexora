"""What the critic may answer, and what an objection does: one a tool can test holds the association until the tool has
run, one nothing here can test limits only what the association may be taken to mean."""

from __future__ import annotations

import pytest

from plexora.intelligence.critic import brief, gates, rivals
from plexora.intelligence.record import actions
from plexora.intelligence.record.store import InquiryStore
from plexora.intelligence.tests._cases import Rig, fake

TREG = {"subject": "Treg", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}
UP, DOWN = {"R": [0.3], "NR": [0.1]}, {"R": [0.1], "NR": [0.3]}
CRITIC = {"kind": "model", "name": "critic"}
CLAIM = "Treg cells are higher in R than NR"
TOOLS = [{"name": "compare", "function": "tl.compareGroups", "does": "Compares groups",
          "settings": ["region", "minCells"]},
         "pp.detectBatchEffect"]
FIRST, SECOND = ["P01_pre", "P04_pre", "P05_pre"], ["P02_post", "P06_post", "P07_post"]


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def objection(says="The tissue edge holds the extra cells", *, lens="technical", tool="compare", settings=None,
              predicts="No difference once the edge is left out", untestable=False):
    rule = {"tool": tool, "settings": {"region": "inner"} if settings is None else settings} if tool else None
    return {"lens": lens, "says": says, "predicts": predicts, "untestable_here": untestable, "rule_out": rule}


def accept(*items, claim=CLAIM, tools=TOOLS):
    return rivals.accept({"objections": list(items)}, tools=tools, claim=claim)


UNTESTABLE = objection("A shared vessel brings both in", lens="biological", tool=None, untestable=True,
                       predicts="Vessel cells sit beside every Treg")


# -- the answer -----------------------------------------------------------------------------------------------


def test_a_sound_objection_comes_through_with_the_name_its_results_carry():
    kept, refused = accept(objection(), UNTESTABLE)
    assert refused == []
    assert [k["lens"] for k in kept] == ["technical", "biological"]
    assert kept[0]["rule_out"] == {"tool": "compare", "function": "tl.compareGroups", "settings": {"region": "inner"}}
    assert kept[1]["rule_out"] is None and kept[1]["untestable_here"]


@pytest.mark.parametrize("item, why", [
    (objection(predicts="  "), "predicts nothing"),
    (objection(tool="sp.madeUp"), "not a tool on the list"),
    (objection(settings={"radius": "20"}), "no setting called radius"),
    (objection("Treg cells are higher in R than in NR"), "says the claim again"),
    (objection("Treg cells are not higher in R than NR"), "says the claim again"),
    (objection(predicts="Treg cells are higher in R than NR."), "predicts what the claim predicts"),
    (objection(lens="other"), "`lens` is one of"),
    (objection(""), "says nothing"),
    (objection("word " * 100), "too long"),
    ("not an object", "`lens`"),
])
def test_what_code_refuses(item, why):
    kept, refused = accept(item)
    assert kept == [] and len(refused) == 1 and why in refused[0]["message"], refused


def test_duplicates_a_second_technical_one_and_a_fourth_are_refused():
    others = [objection(s, lens="biological", tool=None, untestable=True)
              for s in ("Stromal density pulls them together", "Activated effector cells carry the same marker",
                        "Necrosis removes the neighbors")]
    kept, refused = accept(others[0], others[0], *others[1:], objection())
    assert [k["says"] for k in kept] == [o["says"] for o in others]
    assert [r["message"] for r in refused[:2]] == ["objection 2: it was already said",
                                                   "objection 5: at most 3 objections"]
    # Of two technical ones the first that can be tested is kept.
    loose = objection("Spillover from a neighbor marks them", tool=None, untestable=True)
    kept, refused = accept(loose, objection())
    assert [k["says"] for k in kept] == [objection()["says"]] and "one technical" in refused[0]["message"]
    kept, refused = accept(UNTESTABLE)
    assert len(kept) == 1 and refused == [{"index": None, "message": "no objection asks whether the pattern is real"}]


def test_the_brief_says_what_was_already_objected_and_what_already_ran():
    seen = {"claim": {"text": CLAIM}, "objections": [{"says": "The tissue edge holds extra cells", "state": "open"}],
            "evidence": [{"run": "r1", "tool": "tl.compareGroups",
                          "settings": {"groupBy": "response", "minCells": 30}}]}
    assert "already said" in accept(objection(), claim=seen)[1][0]["message"]
    one = "Small samples carry the difference"
    for settings in ({}, {"minCells": "30.0"}):
        assert "already behind the claim" in accept(objection(one, settings=settings), claim=seen)[1][0]["message"]
    assert accept(objection(one, settings={"minCells": "100"}), claim=seen)[1] == []


def test_a_reply_that_is_not_one_and_an_empty_one():
    for wrong in (None, [], "x", {"objections": "none"}):
        assert rivals.accept(wrong, tools=TOOLS, claim=CLAIM)[0] == []
        assert rivals.problems(wrong, tools=TOOLS, claim=CLAIM)
    assert accept() == ([], [])
    # Nothing to object to is an answer; a list is never filled by a second paid call.
    assert rivals.problems({"objections": []}, tools=TOOLS, claim=CLAIM) == []
    assert rivals.problems({"objections": [UNTESTABLE, objection(tool="x")]}, tools=TOOLS, claim=CLAIM) == []


def test_the_call_offers_only_the_tools_it_may_name():
    sent = rivals.packet({"claim": {"text": CLAIM}}, TOOLS)
    assert sent["task"] == "chat.critic" and len(sent["system"]) < 1800
    rule = sent["schema"]["properties"]["objections"]["items"]["properties"]["rule_out"]["anyOf"][0]
    assert rule["properties"]["tool"]["enum"] == ["compare", "pp.detectBatchEffect"]
    assert '"region"' in sent["user"] and "tl.compareGroups" not in sent["user"]
    assert sent == rivals.packet({"claim": {"text": CLAIM}}, TOOLS)


def test_the_schema_is_one_a_provider_takes():
    wire = pytest.importorskip("spatialagents.schema")
    assert wire.structured(rivals.schema(TOOLS)) is not None
    said = {"objections": [{**objection(), "rule_out": {"tool": "compare", "settings": [
        {"key": "region", "value": "inner"}]}}]}
    assert rivals.accept(wire.decode(said, rivals.schema(TOOLS)), tools=TOOLS, claim=CLAIM)[0][0]["rule_out"][
        "settings"] == {"region": "inner"}


# -- what an objection does -----------------------------------------------------------------------------------


def treg(rig):
    """The claim, shown in two sets of patients that do not overlap."""
    claim = rig.claim(CLAIM, question=rig.question("Tregs and response"), fields=TREG)
    for label, samples in (("one", FIRST), ("two", SECOND)):
        fake(rig, [("Treg", 0.4, 0.01)], means=UP, label=label, samples=samples, arguments={"includeSamples": samples})
    assert rig.status(claim) == "supported"
    return claim


def due(rig, claim):
    held = rig.store.claim(claim)
    return gates.due(held, rig.store.assessment(claim, held["scope_fp"]))


def raised(rig, claim, *items):
    kept, _ = rivals.accept({"objections": list(items)}, tools=TOOLS, claim=brief.brief(rig.store, claim))
    assert len(kept) == len(items)
    return rivals.record(rig.store, claim, kept, by=CRITIC)["objections"]


def edge_run(rig, *, effect=0.4, q=0.01, label="inner", region="inner", samples=FIRST):
    return fake(rig, [("Treg", effect, q)], means=UP if effect > 0 else DOWN, label=label, samples=samples,
                arguments={"includeSamples": samples, "region": region})


def test_a_testable_technical_objection_holds_the_association_until_its_run_says_otherwise(rig):
    claim = treg(rig)
    assert due(rig, claim)
    [made] = raised(rig, claim, objection())
    assert made["state"] == "open" and made["limits"] == "association"
    assert rig.status(claim) == "weak" and f"assumption_open:{made['id']}" in rig.reasons(claim)
    assert not due(rig, claim)

    edge_run(rig, label="outer", region="outer")                        # the right tool, other settings
    assert rivals.settle(rig.store) == {"claims": [], "revision": None}
    assert rig.status(claim) == "weak"

    ref = edge_run(rig)
    moved = rivals.settle(rig.store)
    assert [(c["id"], c["before"], c["after"]) for c in moved["claims"]] == [(claim, "weak", "supported")]
    [now] = rivals.of(rig.store, claim)
    assert now["state"] == "ruled_out" and now["answer"] == {"ref": ref, "says": "the claim held in it"}
    assert rivals.settle(rig.store)["claims"] == []
    assert not due(rig, claim), "these patients were argued over already"


def test_an_objection_whose_run_goes_against_the_claim_stands(rig):
    claim = treg(rig)
    raised(rig, claim, objection())
    ref = edge_run(rig, q=0.7)
    rivals.settle(rig.store)
    [now] = rivals.of(rig.store, claim)
    assert now["state"] == "open" and now["answer"] == {"ref": ref, "says": "the claim did not hold in it"}
    assert any(r.startswith("assumption_open") for r in rig.reasons(claim)) and rig.status(claim) != "supported"


def test_an_objection_is_open_again_when_the_run_that_answered_it_goes_stale(rig):
    claim = treg(rig)
    raised(rig, claim, objection())
    record = rig.store.evidenceByRef(edge_run(rig))
    rivals.settle(rig.store)
    assert rig.status(claim) == "supported"
    rig.store.transact("stale", lambda tx: tx.emit("evidence.invalidated", {
        "id": record["id"], "validity": "stale", "detail": {}}))
    rivals.settle(rig.store)
    assert rivals.of(rig.store, claim)[0]["state"] == "open" and rig.status(claim) == "weak"


def test_a_check_that_is_not_about_the_claim_lets_go_and_names_its_run(rig):
    claim = treg(rig)
    raised(rig, claim, objection("A batch follows the groups", tool="pp.detectBatchEffect", settings={}))
    assert rig.status(claim) == "weak"
    ref = fake(rig, [("batch", 0.1, 0.6)], function="pp.detectBatchEffect", label="batch")
    rivals.settle(rig.store)
    [now] = rivals.of(rig.store, claim)
    assert now["state"] == "run" and now["answer"]["ref"] == ref and "read what it shows" in now["answer"]["says"]
    assert rig.status(claim) == "supported"


def test_the_claims_own_results_never_answer_an_objection_to_it(rig):
    claim = treg(rig)
    kept, _ = rivals.accept({"objections": [objection(settings={})]}, tools=TOOLS, claim=CLAIM)
    rivals.record(rig.store, claim, kept, by=CRITIC)
    assert rig.status(claim) == "weak"
    # Nor does the same tool run on something else.
    fake(rig, [("NK cells", 0.4, 0.01)], means=UP, label="nk", arguments={"minCells": 5})
    rivals.settle(rig.store)
    assert rig.status(claim) == "weak"


def test_an_untestable_rival_limits_the_reading_and_leaves_the_association(rig):
    claim = treg(rig)
    before = rig.reasons(claim)
    [made] = raised(rig, claim, UNTESTABLE)
    assert made["state"] == "untestable" and made["limits"] == "interpretation"
    assert rig.status(claim) == "supported" and rig.reasons(claim) == before
    assert rivals.limits(rig.store, claim) == [UNTESTABLE["says"]]
    assert not due(rig, claim)
    # A reading written later has the limit of what it rests on.
    reading = rig.claim("Tregs are recruited in responders", fields={
        "subject": "Treg", "object": "response", "relation": "mechanism"})
    actions.requires(rig.store, reading, [claim])
    assert rivals.limits(rig.store, reading) == [UNTESTABLE["says"]]


def test_a_testable_biological_rival_holds_the_reading_not_the_association(rig):
    claim = treg(rig)
    reading = rig.claim("Tregs are recruited in responders", fields={
        "subject": "Treg", "object": "response", "relation": "mechanism"})
    actions.requires(rig.store, reading, [claim])
    [made] = raised(rig, claim, objection("A lymphoid aggregate holds both", lens="biological",
                                          predicts="No difference outside aggregates"))
    assert rig.status(claim) == "supported" and f"assumption_open:{made['id']}" in rig.reasons(reading)
    assert rivals.limits(rig.store, reading) == rivals.limits(rig.store, claim) == ["A lymphoid aggregate holds both"]
    edge_run(rig)
    rivals.settle(rig.store)
    assert f"assumption_open:{made['id']}" not in rig.reasons(reading) and rivals.limits(rig.store, reading) == []


def test_a_person_settles_an_objection_and_the_runs_leave_it_alone(rig):
    claim = treg(rig)
    [made] = raised(rig, claim, objection())
    actions.addressAssumption(rig.store, made["id"])
    assert rig.status(claim) == "supported"
    edge_run(rig, q=0.7)
    rivals.settle(rig.store)
    assert rivals.of(rig.store, claim)[0]["state"] == "addressed"


def test_the_critic_having_run_is_kept_when_it_found_nothing_and_a_repeat_adds_nothing(rig):
    claim = treg(rig)
    assert rivals.record(rig.store, claim, [], by=CRITIC)["objections"] == []
    assert not due(rig, claim) and rig.status(claim) == "supported"
    raised(rig, claim, objection())
    kept, _ = rivals.accept({"objections": [objection()]}, tools=TOOLS, claim=CLAIM)
    rivals.record(rig.store, claim, kept, by=CRITIC)
    assert len(rivals.of(rig.store, claim)) == 1
    with pytest.raises(actions.ActionError):
        rivals.record(rig.store, "c_none", kept, by=CRITIC)


def test_the_log_rebuilds_what_the_critic_did(rig):
    claim = treg(rig)
    raised(rig, claim, objection(), UNTESTABLE)
    edge_run(rig)
    rivals.settle(rig.store)
    before = (rivals.of(rig.store, claim), rig.status(claim), rivals.limits(rig.store, claim))
    rig.store.replay()
    assert (rivals.of(rig.store, claim), rig.status(claim), rivals.limits(rig.store, claim)) == before
    path = rig.store.path
    rig.store.close()
    reopened = InquiryStore(path)
    assert rivals.of(reopened, claim) == before[0]
    reopened.close()
