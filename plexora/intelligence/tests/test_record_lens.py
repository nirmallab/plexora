"""An incognito chat's part of the investigation: a lens that sees only its
own questions and claims; evidence that is every chat's but links to claims
in the lens of the chat that ran it; promotion that merges an identical claim
as independent support, sets an opposite one beside its rival, and copies
nothing; how a lens compares with the shared graph; retiring a deleted chat's
lens; and the log that rebuilds all of it."""

from __future__ import annotations

from plexora.intelligence.record import SCHEMA_VERSION

import sqlite3

import pytest

from plexora.intelligence.record import actions, propagate, views
from plexora.intelligence.record.store import ALL, MIGRATIONS, InquiryStore
from plexora.intelligence.tests._cases import Rig, fake
from scimappro.catalog import session as _session

scopeContext = _session.scopeContext

LENS = "br_blind"
OTHER = "br_other"
TREG = {"subject": "Treg", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}
TREG_DOWN = {**TREG, "direction": "down"}
MEANS_UP = {"R": [0.3], "NR": [0.1]}


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def claimIn(rig, lens, text, *, question=None, fields=None):
    """A claim made in `lens`, as an incognito chat's conversation makes one."""
    def work(tx):
        made = actions.addClaim(tx, text, by={"kind": "model", "name": "assistant", "chat": lens}, fields=fields,
                                dataset=rig.dataset, **rig.shared())
        if question:
            actions._edge(tx, question, made["id"], "motivates")
        actions.linkExisting(tx, made, aliasesFor=rig.aliases)
        propagate.finish(tx, propagate.reassess(tx, [made["id"]]))
        return made["id"]
    made, _ = rig.store.view(lens).transact(f"claim:{text}:{question}", work)
    return made


def questionIn(rig, lens, text):
    made, _ = rig.store.view(lens).transact(f"q:{text}", lambda tx: actions.addQuestion(tx, text, by="user"))
    return made


def ranIn(rig, lens, rows, **options):
    """A run made in an incognito chat (its journal row carries the lens)."""
    with scopeContext({"chat_id": lens, "isolation": "incognito"}):
        return fake(rig, rows, **options)


def test_a_lens_sees_only_its_own_nodes_and_never_joins_another(rig):
    shared = rig.question("Do responders have more Tregs?")
    mine = questionIn(rig, LENS, "Are Tregs enriched in responders?")
    theirs = questionIn(rig, OTHER, "Is anything enriched?")
    assert [q["id"] for q in rig.store.nodes("question")] == [shared]
    assert [q["id"] for q in rig.store.view(LENS).nodes("question")] == [mine]
    assert rig.store.node(mine) is None and rig.store.view(LENS).node(shared) is None     # a foreign id is not there
    assert {q["id"] for q in rig.store.view(ALL).nodes("question")} == {shared, mine, theirs}
    assert rig.store.nodeRow(mine)["lens"] == LENS
    claim = claimIn(rig, LENS, "Treg cells are higher in R than NR", question=mine, fields=TREG)
    assert [e["dst"] for e in rig.store.view(LENS).edgesFrom(mine)] == [claim] and rig.store.edgesFrom(mine) == []
    with pytest.raises(actions.ActionError, match="never joins two lenses"):
        rig.store.transact("cross", lambda tx: actions._edge(tx, shared, claim, "motivates"), lens=ALL)
    with pytest.raises(actions.ActionError):                    # from the shared graph the lens's node is not there
        rig.store.transact("cross2", lambda tx: actions._edge(tx, shared, claim, "motivates"))
    assert views.ledger(rig.store.view(LENS))["questions"][0]["id"] == mine
    assert [q["id"] for q in views.ledger(rig.store)["questions"]] == [shared]


def test_evidence_is_every_chats_and_links_to_claims_in_the_lens_of_the_chat_that_ran_it(rig):
    shared = rig.claim("Treg cells are higher in R than NR", fields=TREG)
    mine = claimIn(rig, LENS, "Treg cells are higher in R than NR", fields=TREG)
    ref = ranIn(rig, LENS, [("Treg", 0.4, 0.01)], means=MEANS_UP)
    assert rig.session.entry(ref)["lens"] == LENS and rig.session.entry(ref)["chat"] == LENS
    evidence = rig.store.evidenceByRef(ref)
    assert evidence is not None and rig.store.view(LENS).evidenceByRef(ref) == evidence
    assert [l["evidence_id"] for l in rig.store.view(LENS).links(claim=mine)] == [evidence["id"]]
    assert rig.store.links(claim=shared) == []
    assert rig.store.view(LENS).status(mine) == "weak" and rig.store.status(shared) == "untested"
    published = [p for p in rig.published if p]
    assert published[-1].get("lens") == LENS                     # only that chat's pages hear it


def test_promoting_an_identical_claim_merges_it_as_independent_support(rig):
    shared = rig.claim("Treg cells are higher in R than NR", fields=TREG)
    ref = fake(rig, [("Treg", 0.4, 0.01)], means=MEANS_UP)          # a shared run: its evidence links the shared claim
    mine = claimIn(rig, LENS, "Treg cells are higher in R than NR", fields=TREG)   # and, made later, the lens's too
    evidence = rig.store.evidenceByRef(ref)["id"]
    assert [l["evidence_id"] for l in rig.store.view(LENS).links(claim=mine)] == [evidence]
    rig.store.view(LENS).transact("finding", lambda tx: tx.emit("finding.linked", {"finding_id": "fd_1",
                                                                                   "claim_id": mine}))
    out = actions.promote(rig.store, LENS, [], finding_ids=["fd_1"])
    assert out["merged"] == [{"from": mine, "into": shared}] and out["promoted"] == []
    support = rig.store.node(shared)["props"]["independent_support"]
    assert [(s["lens"], s["from"]) for s in support] == [(LENS, mine)]
    assert rig.store.findingLink("fd_1")["claim_id"] == shared     # the finding follows its claim
    assert [l["evidence_id"] for l in rig.store.links(claim=shared)] == [evidence]   # cited once
    assert rig.store.aliasOf(mine) == shared and rig.store.view(LENS).claims() == []


def test_promoting_an_opposite_claim_sets_it_beside_its_rival_and_overwrites_nothing(rig):
    question = questionIn(rig, LENS, "Do Tregs differ with response?")
    shared = rig.claim("Treg cells are higher in R than NR", fields=TREG)
    mine = claimIn(rig, LENS, "Treg cells are lower in R than NR", question=question, fields=TREG_DOWN)
    out = actions.promote(rig.store, LENS, [question])
    assert set(out["promoted"]) == {question, mine} and out["contradicts"] == [{"claim": mine, "rival": shared}]
    assert rig.store.edge(mine, shared, "contradicts") and rig.store.edge(mine, shared, "alternative_to")
    assert rig.store.node(mine)["title"] == "Treg cells are lower in R than NR"
    assert rig.store.node(shared)["title"] == "Treg cells are higher in R than NR"
    assert [e["dst"] for e in rig.store.edgesFrom(question, "motivates")] == [mine]   # it came with its question
    assert rig.store.view(LENS).nodes() == []


def test_an_edge_to_what_stays_behind_is_retired_on_promotion(rig):
    question = questionIn(rig, LENS, "Treg and NK?")
    first = claimIn(rig, LENS, "Treg cells are higher in R than NR", fields=TREG)
    second = claimIn(rig, LENS, "NK cells are higher in R than NR", fields={**TREG, "subject": "NK cells"})
    rig.store.view(LENS).transact("rival", lambda tx: actions._edge(tx, first, second, "alternative_to"))
    actions.promote(rig.store, LENS, [first])
    assert rig.store.view(ALL).edge(first, second, "alternative_to")["retired_rev"] is not None
    assert rig.store.view(LENS).node(second) is not None and rig.store.node(first) is not None
    assert question in {n["id"] for n in rig.store.view(LENS).nodes("question")}


def test_compare_says_how_a_lens_stands_against_the_shared_graph(rig):
    rig.claim("Treg cells are higher in R than NR", fields=TREG)
    rig.question("Do responders have more Tregs?")
    same = claimIn(rig, LENS, "Treg cells are higher in R than NR", fields=TREG)
    opposite = claimIn(rig, LENS, "Treg cells are lower in R than NR", fields=TREG_DOWN)
    fresh = claimIn(rig, LENS, "B cells cluster near vessels", fields={"subject": "B cells", "object": "vessel",
                                                                        "relation": "association"})
    asked = questionIn(rig, LENS, "Do responders have more Tregs?")
    verdicts = {i["id"]: i["verdict"] for i in views.compare(rig.store.view(LENS), rig.store)["items"]}
    assert verdicts == {same: "converges", opposite: "diverges", fresh: "untested", asked: "converges"}


def test_retiring_a_deleted_chats_lens_keeps_the_log_and_the_evidence(rig):
    question = questionIn(rig, LENS, "Blind question")
    mine = claimIn(rig, LENS, "Treg cells are higher in R than NR", question=question, fields=TREG)
    ref = ranIn(rig, LENS, [("Treg", 0.4, 0.01)], means=MEANS_UP)
    rig.store.keepIntake("in_1", "pending", {"kind": "person"}, {}, lens=LENS)
    out = actions.retireLens(rig.store, LENS)
    assert out["retired"] == 2 and rig.store.view(LENS).nodes() == []
    assert rig.store.view(LENS).intake("in_1") is None
    assert rig.store.evidenceByRef(ref) is not None                         # the dataset's, not the chat's
    assert all(l["retired_rev"] for l in rig.store.view(ALL).links(claim=mine, retired=True))
    assert [e["event_type"] for e in rig.store.events(out["revision"] - 1)][-1] == "lens.retired"
    assert rig.store.view(ALL).nodeRow(mine)["retired_rev"] is not None


def test_replay_rebuilds_lenses_promotions_and_retirements(rig):
    shared = rig.claim("Treg cells are higher in R than NR", fields=TREG)
    fake(rig, [("Treg", 0.4, 0.01)], means=MEANS_UP)
    claimIn(rig, LENS, "Treg cells are higher in R than NR", fields=TREG)
    questionIn(rig, OTHER, "Kept in its lens")
    opposite = claimIn(rig, LENS, "Treg cells are lower in R than NR", fields=TREG_DOWN)
    actions.promote(rig.store, LENS, [opposite])
    questionIn(rig, "br_gone", "Retired with its chat")
    actions.retireLens(rig.store, "br_gone")
    before = rig.store.snapshot()
    rig.store.replay()
    assert rig.store.snapshot() == before
    assert rig.store.node(shared) is not None and rig.store.node(opposite) is not None
    assert {n["lens"] for n in rig.store.view(ALL).nodes()} == {None, LENS, OTHER}


def test_merging_two_claims_that_cite_the_same_evidence_no_longer_fails(rig):
    a = rig.claim("Treg cells are higher in R than NR", fields=TREG)
    fake(rig, [("Treg", 0.4, 0.01)], means=MEANS_UP)
    b = rig.claim("Treg cells are higher in responders than non-responders", fields=TREG)
    assert rig.store.links(claim=a) and rig.store.links(claim=b)
    actions.decide(rig.store, b, "merge", fields={"into": a}, by="user")
    assert rig.store.aliasOf(b) == a and len(rig.store.links(claim=a)) == 1


def test_a_schema_3_store_gains_lenses_when_it_opens(tmp_path):
    path = tmp_path / "inquiry.sqlite"
    db = sqlite3.connect(path)
    for number, schema in MIGRATIONS[:3]:
        db.executescript(schema)
        db.execute(f"PRAGMA user_version = {number}")
    db.commit()
    db.close()
    store = InquiryStore(path)
    try:
        assert store.userVersion() == SCHEMA_VERSION
        made, _ = store.view(LENS).transact("q", lambda tx: actions.addQuestion(tx, "Mine", by="user"))
        assert store.view(LENS).node(made)["lens"] == LENS and store.node(made) is None
    finally:
        store.close()
