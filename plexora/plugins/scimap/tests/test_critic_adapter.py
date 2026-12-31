"""The critic for a notebook (server/critic.py): off unless switched on, asked once about a claim the record would
call supported, its objections listed with the hypothesis and told with the verdict."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import agentsteps, asked, critic, door, jobs, questions, study  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402,F401
from plexora.plugins.scimap.tests.test_study_record import _asked  # noqa: E402

if not study.available():
    pytest.skip("this SCIMAP Pro keeps no study record", allow_module_level=True)

ANSWER = {"objections": [{"lens": "technical", "says": "Slides stained in separate batches differ between the arms",
                          "predicts": "No difference within one staining batch", "rule_out": None,
                          "untestable_here": True}]}


def _switch(nb, value):
    jobs._change(jobs._study(nb), lambda kept: kept["jobs"].update(critic=value))  # noqa: SLF001


@pytest.fixture
def switched(world):  # noqa: F811
    _switch(world.id, True)
    yield world
    _switch(world.id, False)


class Ask:
    def __init__(self):
        self.packets = []

    def __call__(self, notebook_id, packet):
        self.packets.append(packet)
        return ANSWER, "scripted", 2


def test_it_is_off_until_it_is_switched_on(world):  # noqa: F811
    ask = Ask()
    assert critic.on(world.id) is False
    assert critic.argue(world.id, "h_none", ask=ask) is None and not ask.packets
    _switch(world.id, True)
    try:
        assert critic.on(world.id) is True
    finally:
        _switch(world.id, False)


def test_a_supported_claim_is_argued_once_and_the_objection_is_listed(switched):
    nb = switched.id
    _, h = _asked(nb)
    assert questions.test(nb, h)["status"] == "supported"
    door.sync(nb)
    ask = Ask()
    made_ = critic.argue(nb, h, ask=ask)
    assert made_ and made_["credits"] == 2 and len(ask.packets) == 1
    assert [o["says"] for o in made_["objections"]] == [ANSWER["objections"][0]["says"]]
    assert "compare" in ask.packets[0]["user"], "the tools it may name are offered"
    listed, = critic.of(nb, h)
    assert listed["by"] == "critic" and listed["state"] == "untestable"
    row = next(x for q in questions.ledger(nb)["questions"] for x in q["hypotheses"] if x["id"] == h)
    assert [(o["by"], o["text"]) for o in row["objections"]] == [("critic", listed["text"])]
    assert jobs._read(jobs._study(nb))["ledger"][-1]["credits"] == 2  # noqa: SLF001
    assert critic.argue(nb, h, ask=ask) is None and len(ask.packets) == 1, "already heard on these patients"


def test_the_verdict_told_carries_objections_only_when_the_critic_has_some(world, monkeypatch):  # noqa: F811
    nb, by = world.id, {"kind": "assistant"}
    between = {"by": "arm", "replicate": "patient"}
    text = "Macrophages are fewer in the responder arm"
    held = asked.Expected(nb, by, tool="composition", params={}, between=between, question=f"{text}?",
                          hypotheses=[{"text": text, "row": ["Macrophage"], "expect": "less", "group": "responder"}])
    assert held.ids and not held.refused
    out = agentsteps.analyze(nb, "composition", {}, between=between, confirm=True, by=by, on_step=held.heard())

    monkeypatch.setattr(critic, "argue", lambda *a, **k: None)
    told, = held.ended(out)["hypotheses"]
    assert told["verdict"].startswith("Supported") and "objections" not in told

    said = {"id": "a_1", "says": "Batches differ", "state": "open", "rule_out": {"tool": "compare"}}
    monkeypatch.setattr(critic, "argue", lambda *a, **k: {"objections": [said], "credits": 0})
    told, = held.ended(out)["hypotheses"]
    assert told["objections"] == [{k: said[k] for k in ("says", "state", "rule_out")}]
