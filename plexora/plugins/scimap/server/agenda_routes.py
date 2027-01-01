"""The agenda's requests (agenda.py). They need no assistant and no credits.

    GET  /api/notebooks/<id>/agenda     {next, moves, limits, cannot, tasks}: "Next" is up to three moves, each with why
    POST /api/notebooks/<id>/agenda     {do: pin | unpin | dismiss | restore, move}: the same, after the change
    POST /api/notebooks/<id>/agenda/act {move}: make a move code can make (a step); the agenda after it
"""

from __future__ import annotations

from plexora.plugins.scimap.server import agenda, asked, store
from plexora.plugins.scimap.server.adapter import RunError
from plexora.plugins.scimap.server.routes import _body, _guarded, _ok, scimap_bp


def _known(notebook_id):
    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    asked.catch_up(notebook_id)


@scimap_bp.route("/api/notebooks/<notebook_id>/agenda", methods=["GET"])
@_guarded
def get_agenda(notebook_id):
    _known(notebook_id)
    return _ok(agenda=agenda.view(notebook_id))


@scimap_bp.route("/api/notebooks/<notebook_id>/agenda", methods=["POST"])
@_guarded
def mark_agenda(notebook_id):
    _known(notebook_id)
    body = _body()
    return _ok(agenda=agenda.mark(notebook_id, body.get("do"), body.get("move")))


@scimap_bp.route("/api/notebooks/<notebook_id>/agenda/act", methods=["POST"])
@_guarded
def act_agenda(notebook_id):
    _known(notebook_id)
    wanted = str(_body().get("move") or "")
    move = next((m for m in agenda.compute(notebook_id)["moves"] if m["id"] == wanted), None)
    if move is None:
        raise RunError("invalid_input", "That move is no longer open.", title=agenda.MOVE_REFUSED)
    did = agenda.act(notebook_id, move, by={"kind": "person"})
    return _ok(did=did, agenda=agenda.view(notebook_id))
