"""The Questions and Map views' requests (questions.py). They need no assistant: a person asks, declares and tests.

    GET  /api/notebooks/<id>/questions         the ledger; ?forms=1 adds what the test form offers, ?map=1 the map,
                                               ?findings=1 what the steps found (story.py), ?ideas=1 what to try
                                               next (ideas.py)
    POST /api/notebooks/<id>/ideas             {do: think | dismiss | test | started | restore | auto, idea}
    POST /api/notebooks/<id>/questions         one thing said: {kind, text, question, hypothesis, role, form|test, run}
    POST /api/notebooks/<id>/questions/test    {hypothesis}: run its declared test; the page follows the steps
"""

from __future__ import annotations

import logging

from flask import request

from plexora.plugins.scimap.server import asked, notebooks, questions, store
from plexora.plugins.scimap.server.routes import _body, _guarded, _ok, scimap_bp

log = logging.getLogger("plexora.scimap.questions")


def _say(notebook_id, forms=False, graph=False, findings=False, ideas=False):
    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    asked.catch_up(notebook_id)
    shown = notebooks.view(notebook_id)
    out = questions.ledger(notebook_id, shown)  # brings the study's record up to date and keeps the words
    if forms:
        out["forms"] = questions.forms(notebook_id, shown)
    if findings or ideas or graph:
        from plexora.plugins.scimap.server import ideas as thought
        from plexora.plugins.scimap.server import story

        found = story.highlights(notebook_id, shown, questions.findings(notebook_id, shown, out))
        thinking = thought.state(notebook_id, shown, found, out)
        out["ideas"] = thinking
        if findings:
            # Written before a hypothesis's word changed, a summary may say what the page no longer does: the steps' own
            # lines stand in until it is written again.
            since = (thinking.get("made") or {}).get("at") or 0
            moved = any((h.get("since") or 0) > since for q in out["questions"] for h in q["hypotheses"])
            written = None if moved else thinking["summary"]
            out["findings"] = {"highlights": story.leading(found, len(found)), "themes": [list(t) for t in story.THEMES],
                               "short": {"text": written, "by": "assistant", "note": " ".join(filter(None, (
                                   thinking.get("summary_note"), (story.in_short(found) or {}).get("note")))) or None}
                               if written else story.in_short(found)}
            from plexora.plugins.scimap.server import cards

            # The page's two tabs: one card for each result, and what the data has not answered (cards.py).
            out["research"] = cards.build(out, out["findings"]["highlights"], thinking, cards.behind(notebook_id, shown))
        if graph:
            out["map"] = questions.graph(notebook_id, shown, out, found, thinking)
    return out


@scimap_bp.route("/api/notebooks/<notebook_id>/questions", methods=["GET"])
@_guarded
def get_questions(notebook_id):
    return _ok(ledger=_say(notebook_id, request.args.get("forms") == "1", request.args.get("map") == "1",
                          request.args.get("findings") == "1", request.args.get("ideas") == "1"))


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


@scimap_bp.route("/api/notebooks/<notebook_id>/research/plot", methods=["GET"])
@_guarded
def research_plot(notebook_id):
    """One value for each sample behind a card of the Research page, read when its evidence is opened."""
    from plexora.plugins.scimap.server import cards

    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    return _ok(plot=cards.plot(notebook_id, request.args.get("card")))


# -- ideas (ideas.py) ------------------------------------------------------------------------


@scimap_bp.route("/api/notebooks/<notebook_id>/ideas", methods=["POST"])
@_guarded
def say_idea(notebook_id):
    """{do: think}: look for papers and write ideas, in the background. {do: dismiss|test|started|restore|auto,
    idea, cell|on}: what a person did with one."""
    from plexora.plugins.scimap.server import ideas

    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    body = _body()
    do = str(body.get("do") or "")
    made = {}
    if do == "think":
        made["started"] = ideas.start(notebook_id, by="person", pay=None if body.get("pay", True) else False)
    else:
        made = ideas.act(notebook_id, str(body.get("idea") or ""), do,
                         cell=body.get("on") if do == "auto" else body.get("cell"))
        if made.get("declared") and made.get("hypothesis"):
            _start(notebook_id, made["hypothesis"])
    return _ok(made=made, ledger=_say(notebook_id, ideas=True, findings=True))


# -- what this study is (profile.py) -------------------------------------------------------------------------


@scimap_bp.route("/api/notebooks/<notebook_id>/profile", methods=["GET"])
@_guarded
def get_profile(notebook_id):
    """The study's profile: each field with where it came from, its three lines and what is not known here."""
    from plexora.plugins.scimap.server import profile

    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    return _ok(**profile.view(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/profile", methods=["POST"])
@_guarded
def set_profile(notebook_id):
    """`{field, value, why}`: a person's word for one field; `{field, clear: true}` takes it back."""
    from plexora.plugins.scimap.server import profile

    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    body = _body()
    try:
        if body.get("clear"):
            return _ok(**profile.clear(notebook_id, str(body.get("field") or "")))
        return _ok(**profile.correct(notebook_id, str(body.get("field") or ""), body.get("value"),
                                     why=str(body.get("why") or "")))
    except (ValueError, KeyError) as e:
        from plexora.plugins.scimap.server.adapter import RunError

        raise RunError("invalid_input", str(e)) from e
