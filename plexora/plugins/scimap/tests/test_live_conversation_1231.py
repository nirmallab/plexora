"""What the live AI test of 2026-12-31 found in the conversation (job B): what the person said must reach the model,
and a turn a restart cut off must end."""

from __future__ import annotations

import json

from plexora.plugins.scimap.server import assistant, profile
from plexora.plugins.scimap.tests.test_assistant import kinds, made, world  # noqa: F401


def _sent(world, since):  # noqa: F811
    """Every text the model was sent in the calls after `since`."""
    return [json.dumps(c["body"]) for c in world.gateway.calls[since:]]


def _record(world, cid):  # noqa: F811
    return assistant.service(world.id).store.load(cid)


def test_a_note_counts_as_told_only_once_a_call_that_carried_it_succeeded(world):  # noqa: F811
    """The standing instructions went into a turn the gateway refused: the next turn tells them again."""
    cid = world.ask("What is in this data?")
    world.settled(cid)
    world.client.patch(world.base + "/assistant", json={"instructions": "Answer in one sentence."})
    world.gateway.fail_with = [(403, "ai_not_entitled")]
    world.settled(world.ask("Which cell types are most common?", conversation_id=cid))
    assert (_record(world, cid).get("told_words") or "") == ""          # refused: nothing was told
    since = len(world.gateway.calls)
    said = world.settled(world.ask("And in each arm?", conversation_id=cid))
    assert "error" not in kinds(said)
    assert any("Standing instructions from the person: Answer in one sentence." in body for body in _sent(world, since))
    assert _record(world, cid)["told_words"] == "Answer in one sentence."
    since = len(world.gateway.calls)
    world.settled(world.ask("Thanks. Which is rarest?", conversation_id=cid))
    newest = _sent(world, since)[0]
    assert newest.count("Standing instructions from the person") == json.dumps(
        world.gateway.calls[since - 1]["body"]).count("Standing instructions from the person")   # not told again


def test_the_lessons_of_the_study_reach_the_model_with_the_next_turn(world, monkeypatch):  # noqa: F811
    """A person's correction became a lesson, and the answers after it never read it: lessons only ever reached the
    model in the card compaction puts in place of dropped turns, and 22 turns did not compact."""
    lesson = "- What the study is: its tissue is colorectal cancer, as a person said."
    monkeypatch.setattr(profile, "lesson_lines", lambda notebook_id: [lesson])
    since = len(world.gateway.calls)
    cid = world.ask("What tissue is this?")
    world.settled(cid)
    assert any("its tissue is colorectal cancer, as a person said" in body for body in _sent(world, since))
    assert _record(world, cid)["told_lessons"] == lesson


def test_a_turn_a_restart_cut_off_ends_and_says_why(world):  # noqa: F811
    cid = world.ask("What is in this data?")
    world.settled(cid)
    chat = assistant.service(world.id)
    chat.wait(cid, 5)                                                       # the finished turn's thread is gone
    # As a restart leaves it: the turn began, retried, and the process was gone.
    chat.store.append_event(cid, {"event": "anchor", "turn": 9})
    chat.store.append_event(cid, {"event": "turn_started", "turn": 9})
    chat.store.append_event(cid, {"event": "retrying", "attempt": 1, "code": "rate_limited", "wait_s": 120})
    chat._looked_over.discard(cid)  # noqa: SLF001 -- a new process has looked at nothing
    said = world.events(cid)
    tail = [e["event"] for e in said["events"]][-3:]
    assert tail == ["retrying", "error", "turn_finished"] and not said["running"]
    stopped = said["events"][-2]
    assert stopped["code"] == "interrupted" and stopped["message"] == assistant.INTERRUPTED
    again = world.events(cid)
    assert [e["event"] for e in again["events"]].count("turn_finished") == [e["event"] for e in said["events"]].count(
        "turn_finished")                                                    # ended once
