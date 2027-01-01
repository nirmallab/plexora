"""Words on the pages after the second live AI test (2026-12-31)."""

from __future__ import annotations

import pytest

pytest.importorskip("spatialagents")

from plexora.intelligence.agenda import moves  # noqa: E402
from plexora.plugins.scimap.server import credits, headlines  # noqa: E402


def test_the_next_move_says_which_question_it_is_about():
    said = moves.compute({"questions": [
        {"id": "q_1", "text": "Do macrophages sit closer to vessels?", "state": "open", "answer": None, "hypotheses": []}]})
    assert [m["title"] for m in said["moves"]] == ["Choose a test: Do macrophages sit closer to vessels?"]


@pytest.mark.parametrize("code, message, says", [
    ("upstream_unavailable", "down", credits.NO_ANSWER),
    ("provider_unavailable", "HTTP 503", credits.NO_ANSWER),
    ("bad_response", "HTTP 502", credits.NO_ANSWER),
    ("unreachable", "Could not reach the BioCognia AI gateway (http://127.0.0.1:1): [Errno 61]", credits.NO_CONNECTION),
    ("insufficient_credits", "Your organisation has no AI credits left.", "Your organization has no AI credits left."),
    ("interrupted", "This answer stopped when Plexora closed. Send your message again to go on.", None),
    ("max_steps", "stopped after 40 model calls", None)])
def test_an_outage_is_told_in_plain_words(code, message, says):
    said = credits.plainly({"event": "error", "code": code, "message": message})
    assert said["message"] == (says or message)
    assert said.get("detail") == (message if says in (credits.NO_ANSWER, credits.NO_CONNECTION) else None)


def test_a_conversation_keeps_the_plain_words(tmp_path):
    from plexora.plugins.scimap.server import assistant

    store = assistant._store_class()(tmp_path)  # noqa: SLF001
    said = store.append_event("cv_x", {"event": "error", "code": "upstream_unavailable", "message": "down"})
    assert said["message"] == credits.NO_ANSWER


def test_cells_of_a_kind_are_several():
    assert headlines.cells_of("Macrophage") == "Macrophage cells" and headlines.cells_of("CD8 T cell") == "CD8 T cells"
