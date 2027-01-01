"""Study home's card "What this study is" (server/profile.py `about`, corrected in place), the Usage and lessons
page (server/learning.py `spend`, `listing`, `widen`, `drop`) and the kind word on what the study established."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import jobs, learning, profile, study  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_study_record import _asked  # noqa: E402

if not study.available():
    pytest.skip("this SCIMAP Pro keeps no study record", allow_module_level=True)


@pytest.fixture
def here(world, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PLEXORA_INTELLIGENCE_DIR", str(tmp_path / "intelligence"))
    study.ensure(world.id)
    path = jobs._path(study.ensure(world.id))  # noqa: SLF001
    path.unlink(missing_ok=True)
    yield world
    path.unlink(missing_ok=True)


def _line(home, field):
    return next(ln for ln in home["about"]["lines"] if ln["field"] == field)


def test_the_card_has_its_lines_each_with_where_it_came_from(here):
    home = here.get("/home").json["home"]
    lines = home["about"]["lines"]
    assert [ln["name"] for ln in lines] == ["Measured", "Tissue", "Disease", "Species", "Design", "Batches", "Panel"]
    for ln in lines:
        assert ln["text"] and isinstance(ln["from"], str) and ln["edit"]["kind"] in ("choice", "names", "part")
        assert not ln["said"]
    measured = _line(home, "modality")
    assert measured["text"].startswith("Multiplexed imaging") and measured["from"] == "From the data"
    assert {o[0] for o in measured["edit"]["options"]} == {"imaging", "spatialTranscriptomics", "scRNASeq"}
    assert _line(home, "design")["edit"]["part"] == "unit"


def test_a_correction_wins_says_you_said_and_can_be_taken_back(here):
    sent = here.post("/profile", field="tissue", value=["lymph node"])
    assert sent.status_code == 200, sent.json
    home = here.get("/home").json["home"]
    tissue = _line(home, "tissue")
    assert tissue["text"] == "Lymph node" and tissue["said"] and tissue["from"] == "You said" and tissue["at"]
    here.post("/profile", field="tissue", clear=True)
    assert not _line(here.get("/home").json["home"], "tissue")["said"]
    refused = here.post("/profile", field="modality", value="pottery")
    assert refused.status_code >= 400


def test_a_gap_says_whether_a_free_source_can_look_it_up(here):
    card = profile.about(here.id)
    gap = card["gap"]
    if gap is None:
        pytest.skip("this panel leaves nothing unknown")
    assert gap["text"] and not gap["text"].endswith(".") and isinstance(gap["lookup"], bool)
    if not gap["lookup"]:
        assert here.post("/profile/lookup", index=0).status_code >= 400


def test_the_usage_page_lists_every_role_and_counts_the_week(here):
    cid = here.ask("Which cells sit next to each other?")
    here.settled(cid)
    page = here.get("/usage").json["page"]
    roles = [r["role"] for r in page["rows"]]
    assert roles[:4] == ["analyst", "reviewer", "reader", "scout"] and "code" in roles
    analyst = page["rows"][0]
    assert analyst["word"] == "Analyst" and analyst["calls"] >= 1 and analyst["does"]
    assert page["calls"] == sum(r["calls"] for r in page["rows"])
    assert learning.spend(here.id, since=10**12)["calls"] == 0          # nothing after a time to come
    assert here.get(f"/usage?conversation={cid}").json["page"] is None


def test_lessons_widen_and_forget_from_the_page(here):
    _q, h = _asked(here.id, text="Are T cells rarer in responders?", said="T cells are rarer in responders")
    here.post(f"/why/{h}", do="reject")
    rows = here.get("/lessons").json["rows"]
    row = next(r for r in rows if "T cells are rarer" in r["text"])
    assert row["from"] == "You rejected a hypothesis" and row["scope"] == "This study only" and row["can_widen"]
    assert row["look_again"] is None
    rows = here.post("/lessons", id=row["id"], do="promote").json["rows"]
    wide = next(r for r in rows if r["id"] == row["id"])
    assert wide["scope"] == "Used in other studies of this kind" and not wide["can_widen"]
    rows = here.post("/lessons", id=row["id"], do="forget").json["rows"]
    assert not any("T cells are rarer" in r["text"] for r in rows)
    assert not any("T cells are rarer" in n["text"] for n in study.store_of(study.of(here.id)).nodes("lesson"))
    assert here.post("/lessons", id=row["id"], do="forget").status_code >= 400


def test_an_established_finding_carries_its_kind_word(here):
    home = here.get("/home").json["home"]
    for row in home["established"]:
        assert row["kind"] in (None, "Known", "Observed", "Tested", "Repeated", "Reading", "Assumed")
