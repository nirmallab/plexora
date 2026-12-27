"""The Questions and Map views' requests (questions.py). They need no assistant: a person asks, declares and tests.

    GET  /api/notebooks/<id>/questions         the ledger; ?forms=1 adds what the test form offers, ?map=1 the map,
                                               ?findings=1 what the steps found
    POST /api/notebooks/<id>/questions         one thing said: {kind, text, question, hypothesis, role, form|test, run}
    POST /api/notebooks/<id>/questions/test    {hypothesis}: run its declared test; the page follows the steps
"""

from __future__ import annotations

import logging

from flask import request

from plexora.plugins.scimap.server import asked, notebooks, questions, store
from plexora.plugins.scimap.server.routes import _body, _guarded, _ok, scimap_bp

log = logging.getLogger("plexora.scimap.questions")


def _say(notebook_id, forms=False, graph=False, findings=False):
    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    asked.catch_up(notebook_id)
    shown = notebooks.view(notebook_id)
    out = questions.ledger(notebook_id, shown)
    if forms:
        out["forms"] = questions.forms(notebook_id, shown)
    if graph:
        out["map"] = questions.graph(notebook_id, shown)
    if findings:
        out["findings"] = questions.findings(notebook_id, shown, out)
    return out


@scimap_bp.route("/api/notebooks/<notebook_id>/questions", methods=["GET"])
@_guarded
def get_questions(notebook_id):
    return _ok(ledger=_say(notebook_id, request.args.get("forms") == "1", request.args.get("map") == "1",
                          request.args.get("findings") == "1"))


@scimap_bp.route("/api/notebooks/<notebook_id>/questions", methods=["POST"])
@_guarded
def say_question(notebook_id):
    body = _body()
    made = {}
    for said in body.get("say") if isinstance(body.get("say"), list) else [body]:
        declared = said.get("test")
        if isinstance(said.get("form"), dict) and said["form"].get("shape"):
            declared = questions.from_form(notebook_id, said["form"])
        # In one request, what follows a new question or hypothesis is about it.
        done = questions.record(notebook_id, str(said.get("kind") or ""), text=said.get("text"),
                                question=said.get("question") or made.get("question"),
                                hypothesis=said.get("hypothesis") or (made.get("hypothesis")
                                                                      if said.get("kind") in ("test", "critique")
                                                                      else None),
                                role=said.get("role"), test=declared, note=said.get("note"),
                                critique=said.get("critique"))
        made.update(done)
        if said.get("run") and made.get("hypothesis"):
            _start(notebook_id, made["hypothesis"])
    return _ok(made=made, ledger=_say(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/questions/test", methods=["POST"])
@_guarded
def test_question(notebook_id):
    hypothesis = str(_body().get("hypothesis") or "")
    questions._hypothesis(questions.load(notebook_id), hypothesis)  # noqa: SLF001 -- refused here, not in the thread
    _start(notebook_id, hypothesis)
    return _ok(started=True)


def _start(notebook_id, hypothesis_id):
    """The test on a thread of its own: its steps go through the notebook's one queue, and the page follows them
    there as it follows any step."""
    from plexora import _work

    def work():
        try:
            questions.test(notebook_id, hypothesis_id, by={"kind": "person", "role": "result"})
        except Exception as exc:  # noqa: BLE001 -- said on the hypothesis, where the person started it
            log.info("a declared test did not run: %s", exc)
            questions.failed(notebook_id, hypothesis_id, str(exc))

    _work.spawn(work, name=f"scimap-test-{hypothesis_id}")
