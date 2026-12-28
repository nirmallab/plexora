"""The study's requests (study.py, notes.py). Nothing on the page asks for them yet: the screens wait for approval.

    GET  /api/studies                       every study with its notebooks
    GET  /api/notebooks/<id>/study          the notebook's study: objective, decisions, lessons, how its patients relate
                                            to the study's other notebooks, notes about the person, design warnings
    POST /api/notebooks/<id>/study          one thing a person says: {do, ...}
                                              objective {text, why, success} | name {text} | join {study}
                                              decide {text, why, instead} | reverse {id, why} | learn {text, applies}
                                              remember {text, title, why} | forget {id}
                                              patients {notebook, patients: same | some | different | sections}
"""

from __future__ import annotations

from plexora.plugins.scimap.server import notes, store, study
from plexora.plugins.scimap.server.adapter import RunError
from plexora.plugins.scimap.server.routes import _body, _guarded, _ok, scimap_bp

_GIVEN = ("text", "why", "instead", "id", "applies", "notebook", "patients", "title")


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
