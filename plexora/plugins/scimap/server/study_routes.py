"""The study's requests (study.py, notes.py, research.py, opportunities.py).

    GET  /api/studies                       every study with its notebooks
    GET  /api/notebooks/<id>/study          the notebook's study: objective, decisions, lessons, how its patients relate
                                            to the study's other notebooks, notes about the person, design warnings
    POST /api/notebooks/<id>/study          one thing a person says: {do, ...}
                                              objective {text, why, success} | name {text} | join {study}
                                              decide {text, why, instead} | reverse {id, why} | learn {text, applies}
                                              remember {text, title, why, about: data | work} | forget {id}
                                              patients {notebook, patients: same | some | different | sections}
    GET  /api/notebooks/<id>/home           the study's home (research.home)
    GET  /api/notebooks/<id>/changed        what moved in this notebook, newest first
    GET  /api/notebooks/<id>/why/<claim>    one hypothesis: for it, against it, rivals, decisions, history
    POST /api/notebooks/<id>/why/<claim>    {do: pin | unpin | freeze | unfreeze | reject | restore}
    POST /api/notebooks/<id>/opportunity    {idea, do: follow | check | drop | back}
    POST /api/notebooks/<id>/branch         {title}: a new notebook on the same data, in the same study
    GET  /api/notebooks/<id>/jobs           the background jobs (jobs.py); PATCH {on, limit, hours, jobs: {key: bool}}
    POST /api/notebooks/<id>/here           the page is open (every minute; {hidden} behind other tabs): what happened while away
    POST /api/notebooks/<id>/away           it was read: not told again
    GET  /api/notebooks/<id>/usage          what the moves cost, by role and kind, and the calls of each conversation
                                            (learning.py; ?conversation= for one)
    GET  /api/notebooks/<id>/lessons        the study's lessons and the ones that hold across studies
    POST /api/notebooks/<id>/lessons        {id, do: promote {scope: data_kind | everywhere} | forget}
    GET  /api/notebooks/<id>/tasks          For you (tasks.py): {open, done, done_count}
    POST /api/notebooks/<id>/tasks          {task, do: answer {value} | cant | later | open}
                                            or {conversation, approval, decision: approve | deny}
"""

from __future__ import annotations

from plexora.plugins.scimap.server import notes, store, study
from plexora.plugins.scimap.server.adapter import RunError
from plexora.plugins.scimap.server.routes import _body, _guarded, _ok, scimap_bp

_GIVEN = ("text", "why", "instead", "id", "applies", "notebook", "patients", "title", "about")


@scimap_bp.route("/api/studies", methods=["GET"])
@_guarded
def get_studies():
    return _ok(studies=study.every() if study.available() else [])


@scimap_bp.route("/api/notebooks/<notebook_id>/study", methods=["GET"])
@_guarded
def get_study(notebook_id):
    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    return _ok(**notes.card(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/study", methods=["POST"])
@_guarded
def say_to_study(notebook_id):
    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    if not study.available():
        raise RunError("not_available", "This SCIMAP Pro is too old to keep a study.")
    body = _body()
    do = str(body.get("do") or "")
    if do == "objective":
        made = notes.objective(notebook_id, body.get("text"), why=body.get("why"), success=body.get("success"))
    elif do == "name":
        made = study.rename(study.ensure(notebook_id), body.get("text"))
    elif do == "join":
        study.ensure(notebook_id)
        made = study.join(notebook_id, str(body.get("study") or ""))
    else:
        made = notes.say(notebook_id, do, **{k: body[k] for k in _GIVEN if k in body}, by={"kind": "person"})
    return _ok(made=made, **notes.card(notebook_id))


def _there(notebook_id):
    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)


@scimap_bp.route("/api/notebooks/<notebook_id>/home", methods=["GET"])
@_guarded
def get_home(notebook_id):
    from plexora.plugins.scimap.server import research

    from plexora.plugins.scimap.server import profile

    _there(notebook_id)
    home = research.home(notebook_id)
    home["about"] = profile.about(notebook_id)
    return _ok(home=home)


@scimap_bp.route("/api/notebooks/<notebook_id>/profile/lookup", methods=["POST"])
@_guarded
def look_up_gap(notebook_id):
    """`{index}`: what the free sources say on one thing the study card says is not known here."""
    from plexora.plugins.scimap.server import profile

    _there(notebook_id)
    return _ok(**profile.look_up(notebook_id, _body().get("index") or 0))


@scimap_bp.route("/api/notebooks/<notebook_id>/changed", methods=["GET"])
@_guarded
def get_changed(notebook_id):
    from plexora.plugins.scimap.server import research

    _there(notebook_id)
    return _ok(changed=research.changed(notebook_id)[:research.CHANGES])


@scimap_bp.route("/api/notebooks/<notebook_id>/why/<hypothesis_id>", methods=["GET"])
@_guarded
def get_why(notebook_id, hypothesis_id):
    from plexora.plugins.scimap.server import research

    _there(notebook_id)
    return _ok(why=research.why(notebook_id, hypothesis_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/why/<hypothesis_id>", methods=["POST"])
@_guarded
def decide_on(notebook_id, hypothesis_id):
    from plexora.plugins.scimap.server import record, research

    _there(notebook_id)
    record.decide(notebook_id, hypothesis_id, str(_body().get("do") or ""))
    return _ok(why=research.why(notebook_id, hypothesis_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/opportunity", methods=["POST"])
@_guarded
def do_opportunity(notebook_id):
    from plexora.plugins.scimap.server import opportunities
    from plexora.plugins.scimap.server.assistant_routes import _chat

    _there(notebook_id)
    body = _body()
    if body.get("do") == "check":
        _chat(notebook_id)
    return _ok(made=opportunities.act(notebook_id, str(body.get("idea") or ""), str(body.get("do") or "")))


@scimap_bp.route("/api/notebooks/<notebook_id>/jobs", methods=["GET"])
@_guarded
def get_jobs(notebook_id):
    from plexora.plugins.scimap.server import jobs

    _there(notebook_id)
    return _ok(jobs=jobs.state(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/jobs", methods=["PATCH"])
@_guarded
def set_jobs(notebook_id):
    from plexora.plugins.scimap.server import jobs

    _there(notebook_id)
    return _ok(jobs=jobs.configure(notebook_id, _body()))


@scimap_bp.route("/api/notebooks/<notebook_id>/usage", methods=["GET"])
@_guarded
def get_usage(notebook_id):
    from flask import request

    from plexora.plugins.scimap.server import learning

    _there(notebook_id)
    conversation = request.args.get("conversation") or None
    return _ok(usage=learning.usage(notebook_id, conversation=conversation),
               page=None if conversation else learning.spend(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/lessons", methods=["GET"])
@_guarded
def get_lessons(notebook_id):
    from plexora.plugins.scimap.server import learning

    _there(notebook_id)
    return _ok(lessons=learning.lessons(notebook_id), rows=learning.listing(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/lessons", methods=["POST"])
@_guarded
def set_lesson(notebook_id):
    from plexora.plugins.scimap.server import learning

    _there(notebook_id)
    body = _body()
    lesson, do = str(body.get("id") or ""), body.get("do")
    if do == "promote":
        learning.widen(notebook_id, lesson, str(body.get("scope") or "data_kind"))
    elif do == "forget":
        if not learning.drop(notebook_id, lesson):
            raise RunError("invalid_input", "There is no such lesson.")
    else:
        raise RunError("invalid_input", "A lesson can be promoted or forgotten.")
    return _ok(lessons=learning.lessons(notebook_id), rows=learning.listing(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/here", methods=["POST"])
@_guarded
def page_here(notebook_id):
    from flask import current_app, request

    from plexora.plugins.scimap.server import jobs

    _there(notebook_id)
    hidden = bool((request.get_json(silent=True) or {}).get("hidden"))
    jobs.saw(notebook_id, shown=not hidden)
    jobs.start_ticking(current_app)
    return _ok(away=None if hidden else jobs.away(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/away", methods=["POST"])
@_guarded
def page_back(notebook_id):
    from plexora.plugins.scimap.server import jobs

    _there(notebook_id)
    jobs.back(notebook_id)
    return _ok(away=None)


@scimap_bp.route("/api/notebooks/<notebook_id>/tasks", methods=["GET"])
@_guarded
def get_tasks(notebook_id):
    from plexora.plugins.scimap.server import tasks

    _there(notebook_id)
    return _ok(tasks=tasks.listing(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/tasks", methods=["POST"])
@_guarded
def do_task(notebook_id):
    from plexora.plugins.scimap.server import tasks

    _there(notebook_id)
    body = _body()
    if body.get("approval"):
        from plexora.plugins.scimap.server.assistant_routes import _here

        if not _here():  # an approval lets the assistant act: this computer only, like the message box
            raise RunError("forbidden", "Approvals are given on this computer only.")
        if body.get("decision") not in ("approve", "deny"):
            raise RunError("invalid_input", "The decision is approve or deny.")
        tasks.approve(notebook_id, str(body.get("conversation") or ""), str(body["approval"]), body["decision"] == "approve")
    else:
        tasks.answer(notebook_id, str(body.get("task") or ""), str(body.get("do") or ""), body.get("value"))
    return _ok(tasks=tasks.listing(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/branch", methods=["POST"])
@_guarded
def branch(notebook_id):
    from plexora.plugins.scimap.server import notebooks

    _there(notebook_id)
    context = store.load(notebook_id)["context"]
    made = notebooks.create(context["kind"], context["id"], title=_body().get("title"), data="same")["id"]
    if study.available():
        study.join(made, study.ensure(notebook_id))
    return _ok(notebook=made)
