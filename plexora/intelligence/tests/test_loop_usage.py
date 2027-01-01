"""What a conversation's calls cost, by role and by move, read from its local trace."""

from __future__ import annotations

import sqlite3

from plexora.intelligence.loop import usage


def _trace(path):
    from spatialagents.trace import TraceStore

    held = TraceStore(path)
    held.start_run("c1", "chat", session_id="c1")
    calls = [("plexora.chat.turn", "chat", 100.0, 1_500_000, None), ("plexora.chat.turn", "chat", 110.0, 500_000, None),
             ("plexora.chat.critic", "chat", 111.0, 250_000, None), ("plexora.chat.turn", "keep_warm", 112.0, 1000, None),
             ("plexora.chat.reading", "chat", 113.0, 0, "refused: not JSON"), ("plexora.chat.turn", "chat", 500.0, 9, None)]
    with sqlite3.connect(path) as db:
        for task, kind, at, charged, problem in calls:
            db.execute("INSERT INTO model_calls (run_id, worker, seq, kind, input_uncached, cache_read, cache_write, "
                       "output_tokens, charged_micro, at, task, problem) VALUES ('c1', 0, 1, ?, 10, 1000, 5, 50, ?, ?, "
                       "?, ?)", (kind, charged, at, task, problem))
        db.execute("INSERT INTO tool_calls (run_id, tool, source, ok, at) VALUES ('c1', 'compare', 'host', 0, 105.0)")
        db.execute("INSERT INTO tool_calls (run_id, tool, source, ok, at) VALUES ('c1', 'compare', 'host', 1, 106.0)")
        db.execute("INSERT INTO model_calls (run_id, worker, seq, kind, charged_micro, at, task) "
                   "VALUES ('other', 0, 1, 'chat', 7000000, 105.0, 'plexora.chat.turn')")
    return path


def test_a_call_is_counted_under_the_role_its_task_names(tmp_path):
    got = usage.summary(_trace(tmp_path / "trace.sqlite"), conversation="c1")
    assert got["calls"] == 6 and got["tools"] == 2 and got["tools_failed"] == 1 and got["refused"] == 1
    assert set(got["by_role"]) == {"analyst", "keep_warm", "reader", "reviewer"}
    assert got["by_role"]["analyst"]["calls"] == 3 and got["by_role"]["reviewer"]["credits"] == 25.0
    assert got["by_role"]["reader"]["refused"] == 1 and got["tokens"]["cache_read"] == 6000


def test_a_move_reads_only_the_calls_of_its_conversation_and_time(tmp_path):
    path = _trace(tmp_path / "trace.sqlite")
    got = usage.for_move(path, {"conversation": "c1", "at": 99.0, "seconds": 13})
    assert got["calls"] == 5 and got["credits"] == round((1_500_000 + 500_000 + 250_000 + 1000) / 10_000, 4)
    rows = usage.by_move(path, [{"conversation": "c1", "at": 499.0, "seconds": 2}])
    assert rows[0]["usage"]["calls"] == 1


def test_no_trace_is_no_calls(tmp_path):
    got = usage.summary(tmp_path / "nothing.sqlite")
    assert got["calls"] == 0 and got["by_role"] == {}


def test_roles_from_tasks():
    assert usage.role_of("plexora.chat.critic") == "reviewer" and usage.role_of("chat.ideas") == "scout"
    assert usage.role_of(None) == "analyst" and usage.role_of("x.task", "keep_warm") == "keep_warm"
    assert usage.role_of("scimappro.plan.step") == "scimappro.plan.step"


def test_a_credit_is_the_wallets_credit():
    """The Usage page showed 0.3 credits for a 32-credit conversation: it counted a credit as a million micro-USD."""
    from plexora.ai.credits import CREDIT_MICRO

    assert usage.CREDIT_MICRO == CREDIT_MICRO == 10_000
