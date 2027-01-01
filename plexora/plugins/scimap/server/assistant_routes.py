"""The message box's requests: `/api/notebooks/<id>/assistant...`.

    GET    .../assistant                    what the page opens with: may it be used, how much it does by itself,
                                            the conversation shown and the earlier ones
    PATCH  .../assistant                    its settings: {mode, limits, instructions}
    POST   .../assistant/messages           the person's message {text, after, about, conversation, origin}
    GET    .../assistant/events             ?conversation=&after=&wait=: what happened since (a held poll)
    POST   .../assistant/control            {conversation, action: stop}
    POST   .../assistant/approve            {conversation, approval, decision: approve|deny}
    POST   .../assistant/choose             {conversation}: show an earlier one, or null for a new one
    POST   .../assistant/turns              {conversation, turn, keep}: keep or discard what a turn added
    DELETE .../assistant/<conversation>     delete a conversation; the steps it made stay
    GET    .../assistant/run                the run (runs.py); ?offer=1: what the "Research this" sheet offers
    POST   .../assistant/run                {do: start {objective, questions, new, budget} | pause | resume | steer {text}
                                            | undo | add {credits} | finish}
    GET    .../assistant/credits            ?refresh=1: the ring (credits.py)

Reading is open to everyone who can open the notebook: earlier conversations and what they made do not depend on a
licence or on credit. Only a message needs both, and is refused with the state that says what to do.
These answer this machine only unless the server has a token, like every route that can spend credits.
"""

from __future__ import annotations

import ipaddress

from flask import current_app, jsonify, request

from plexora.plugins.scimap.server import assistant, credits, notebooks, store
from plexora.plugins.scimap.server.adapter import RunError
from plexora.plugins.scimap.server.routes import _body, _guarded, _ok, scimap_bp

BASE = "/api/notebooks/<notebook_id>/assistant"
#: A held poll is answered by then, whatever happened.
WAIT_S = 15.0


def _route(path, **options):
    """A route of the assistant's: guarded, for this machine, with spatialagents' refusals as the plugin's."""
    def register(fn):
        def answer(*args, **kwargs):
            from spatialagents.errors import AgentError

            if not _here():
                return jsonify(success=False, error="forbidden",
                               message="The assistant answers this computer only."), 403
            try:
                return fn(*args, **kwargs)
            except AgentError as exc:
                raise RunError("busy" if exc.code == "conflict" else "invalid_input", str(exc)) from None
        answer.__name__ = fn.__name__
        return scimap_bp.route(BASE + path, **options)(_guarded(answer))
    return register


def _here() -> bool:
    if current_app.config.get("PLEXORA_AUTH_TOKEN"):
        return True
    try:
        return ipaddress.ip_address(request.remote_addr or "").is_loopback
    except ValueError:
        return False


_FOUND = False


def _registered() -> None:
    """Every mounted plugin's capabilities, registered once: a conversation's catalog is frozen when it starts."""
    global _FOUND
    from plexora.agent import registry

    try:
        registry.get("scimap.analyze")
    except Exception:  # noqa: BLE001 -- emptied (a test's), or never filled
        _FOUND = False
    if not _FOUND:
        registry.discover_installed(current_app)
        _FOUND = True


def _chat(notebook_id):
    _registered()
    return assistant.service(notebook_id)


def _charged(chat) -> dict:
    """What each conversation was charged, from the notebook's ledger (spending.py): its second readings and the
    Ideas that followed it included."""
    from plexora.plugins.scimap.server import spending

    try:
        return spending.by_conversation(chat.notebook_id)
    except Exception:  # noqa: BLE001 -- the ring still shows the balance
        return {}


def _costs(chat, charged) -> list:
    """What this notebook's recent questions cost, newest first."""
    return [charged[r["session_id"]] // max(1, int(r.get("turns") or 1))
            for r in chat.store.list(limit=12) if charged.get(r["session_id"])]


def _credits(chat, refresh=False) -> dict:
    charged = _charged(chat)
    said = credits.state(assistant._GATEWAY, refresh=refresh, turns=_costs(chat, charged))  # noqa: SLF001
    said["recent"] = [{"title": r.get("title") or "Untitled", "at": r.get("updated_at") or r.get("created_at"),
                       "credits": round(charged[r["session_id"]] / credits.CREDIT_MICRO, 1)}
                      for r in chat.store.list(limit=6) if charged.get(r["session_id"])]
    return said


@_route("", methods=["GET"])
def assistant_state(notebook_id):
    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    if not credits.entitled():
        # Held back from this licence: the page shows nothing of the assistant.
        return _ok(available=False, held=True, message=None)
    ok, why = assistant.available()
    if not ok:
        return _ok(available=False, message=why)
    chat = _chat(notebook_id)
    settings = chat.settings()
    from plexora.plugins.scimap.server import commands, lookups, summaries

    # Answers from before there were summary cells: the page draws them with the rest.
    caught_up = summaries.public(store.load(notebook_id)) if summaries.catch_up(notebook_id, chat.store) else None
    return _ok(available=True, summaries=caught_up, lookups=lookups.state(), can_command=commands.available(), entitled=assistant._GATEWAY is not None or credits.payer() is not None,  # noqa: SLF001
               settings={k: settings[k] for k in SETTINGS},
               ranges=assistant.LIMIT_RANGE, current=chat.current(), conversations=chat.listing(),
               starters=_starters(notebook_id), disclosure=assistant.DISCLOSURE)


#: What the page is told of a notebook's settings.
SETTINGS = ("mode", "work", "limits", "instructions", "commands", "second_reading")


def _starters(notebook_id) -> list:
    from plexora.plugins.scimap.server import agentsteps

    try:
        return agentsteps.starters(notebook_id)
    except Exception:  # noqa: BLE001 -- the page opens without them
        return []


@_route("", methods=["PATCH"])
def assistant_settings(notebook_id):
    from plexora.plugins.scimap.server import lookups

    settings = _chat(notebook_id).configure(_body())
    return _ok(lookups=lookups.state(), settings={k: settings[k] for k in SETTINGS})


@_route("/credits", methods=["GET"])
def assistant_credits(notebook_id):
    return _ok(credits=_credits(_chat(notebook_id), refresh=request.args.get("refresh") == "1"))


@_route("/messages", methods=["POST"])
def assistant_message(notebook_id):
    chat, body = _chat(notebook_id), _body()
    # A stale "out of credits" must not refuse someone who just added some: the balance is read again first.
    state = _credits(chat)
    if not state["can_send"]:
        state = _credits(chat, refresh=True)
    if not state["can_send"]:
        return jsonify(success=False, error="no_credit", message=state["message"], credits=state), 402
    limits = body.get("limits") if isinstance(body.get("limits"), dict) else None
    if limits:
        chat.configure({"limits": limits})
    sent = chat.ask(body.get("text"), conversation_id=body.get("conversation"), after=body.get("after"),
                    about=body.get("about"), origin=body.get("origin"))
    return _ok(conversation=sent["conversation_id"], after=sent["after"])


def _conversation(chat, given) -> str:
    cid = str(given or chat.current() or "")
    if not cid or not chat.store.exists(cid):
        raise RunError("invalid_input", "That conversation is no longer here.")
    return cid


#: What an event tells the page. Usage and the model's own bookkeeping stay out: the ring reads the balance.
SHOWN = ("anchor", "user_message", "turn_started", "text_delta", "text", "tool_call", "tool_result", "refused", "step", "show", "file", "viewer", "note", "live",
         "approval_requested", "approval_decided", "error", "retrying", "paused", "stopped", "limit", "decided", "checklist",
         "done", "turn_finished", "control", "cites", "tested", "sources", "checks", "checking", "revising", "set_aside", "task")


def _why_paused(event) -> dict:
    """A pause with its reason in a few words: the page shows it on the older ones, where today's balance says nothing."""
    from plexora.plugins.scimap.server import credits

    if event.get("event") != "paused":
        return event
    return {**event, "why": credits.SHORT.get(credits.CODES.get(str(event.get("reason"))))}


@_route("/events", methods=["GET"])
def assistant_events(notebook_id):
    from plexora import _work

    chat = _chat(notebook_id)
    cid = _conversation(chat, request.args.get("conversation"))
    if cid:
        chat.close_cut_off(cid)
    after = max(0, request.args.get("after", 0, type=int) or 0)
    wait = 0.0 if _work.mode() == "cooperative" else min(WAIT_S, max(0.0, request.args.get("wait", 0, type=float)))
    said = chat.events(cid, after, wait if chat.running(cid) and cid not in chat._over else 0.0)  # noqa: SLF001
    from plexora.plugins.scimap.server import summaries

    shown = summaries.answers_look_again(notebook_id, [_why_paused(e) for e in said["events"] if e.get("event") in SHOWN])
    return _ok(conversation=cid, events=shown, after=said["after"],
               running=said["running"] and cid not in chat._over,  # noqa: SLF001
               pending=said["control"]["pending_approvals"])


@_route("/control", methods=["POST"])
def assistant_control(notebook_id):
    chat, body = _chat(notebook_id), _body()
    if body.get("action") != "stop":
        raise RunError("invalid_input", "The action is stop.")
    return _ok(control=chat.control(_conversation(chat, body.get("conversation")), "stop"))


@_route("/approve", methods=["POST"])
def assistant_approve(notebook_id):
    chat, body = _chat(notebook_id), _body()
    if body.get("decision") not in ("approve", "deny"):
        raise RunError("invalid_input", "The decision is approve or deny.")
    return _ok(approval=chat.approve(_conversation(chat, body.get("conversation")), str(body.get("approval") or ""),
                                     body["decision"] == "approve", by="notebook"))


@_route("/choose", methods=["POST"])
def assistant_choose(notebook_id):
    return _ok(**_chat(notebook_id).choose(_body().get("conversation")))


@_route("/turns", methods=["POST"])
def assistant_turn(notebook_id):
    """Keep or discard the steps one turn added. Discarded steps go the way of any removed step: Undo and the
    notebook's deleted steps bring them back."""
    from plexora.plugins.scimap.server import summaries

    chat, body = _chat(notebook_id), _body()
    cid = _conversation(chat, body.get("conversation"))
    turn, keep = body.get("turn"), bool(body.get("keep"))
    if chat.working(cid):
        raise RunError("busy", "It is still working. Stop it first.")
    cells = [c["id"] for c in store.load(notebook_id)["cells"]
             if (c.get("by") or {}).get("conversation") == cid and (c.get("by") or {}).get("turn") == turn]
    view = None
    if not keep and cells:
        said = [s["id"] for s in store.load(notebook_id).get(summaries.KEY) or () if (s.get("conversation"), s["turn"]) == (cid, turn)]
        view = notebooks.apply_ops(notebook_id, [*({"op": "remove_cell", "id": c} for c in reversed(cells)),
                                                 *({"op": "remove_summary", "id": s} for s in said)])
        chat.note(cid, f"[The person discarded the {len(cells)} steps of that turn. They are no longer in the "
                       "notebook; do not build on them.]")
    chat.store.append_event(cid, {"event": "decided", "turn": turn, "keep": keep, "cells": cells})
    return _ok(cells=cells, view=view)


@_route("/run", methods=["GET"])
def assistant_run(notebook_id):
    from plexora.plugins.scimap.server import runs

    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    if request.args.get("offer") == "1":
        _chat(notebook_id)
        return _ok(offer={**runs.offer(notebook_id), "set_aside": _set_aside(notebook_id)})
    from plexora.plugins.scimap.server import jobs

    jobs.saw(notebook_id)
    said = runs.state(notebook_id)
    if said and said["state"] == "working" and not said["alive"]:
        # Plexora was closed during a move: the page opening again carries it on from the record.
        _chat(notebook_id)
        runs.carry_on(notebook_id)
        said = runs.state(notebook_id)
    return _ok(run=said)


def _set_aside(notebook_id) -> dict | None:
    """What the sheet offers about setting patients aside for confirmation (`holdout.offer`); None where it cannot say."""
    from plexora.plugins.scimap.server import holdout

    try:
        return holdout.offer(notebook_id)
    except Exception:  # noqa: BLE001 -- the sheet opens without it
        import logging

        logging.getLogger(__name__).warning("the set-aside offer of %s was not read", notebook_id, exc_info=True)
        return None


@_route("/run", methods=["POST"])
def assistant_run_control(notebook_id):
    from plexora.plugins.scimap.server import runs

    _chat(notebook_id)
    body = _body()
    do = str(body.get("do") or "")
    if do == "set_aside":
        # Patients set aside for confirmation, chosen on the sheet: a person's decision, off unless chosen.
        from plexora.plugins.scimap.server import holdout

        return _ok(set_aside=holdout.choose(notebook_id, bool(body.get("on")), group_by=body.get("group_by"),
                                            why=body.get("why"), by={"kind": "person"}))
    if do == "start":
        return _ok(run=runs.start(notebook_id, body.get("objective"), body.get("questions") or [], body.get("budget"),
                                     new=body.get("new") or []))
    return _ok(run=runs.control(notebook_id, do, text=body.get("text"), credits=body.get("credits")))


@_route("/<conversation_id>", methods=["DELETE"])
def assistant_forget(notebook_id, conversation_id):
    import shutil

    chat = _chat(notebook_id)
    cid = _conversation(chat, conversation_id)
    chat.forget(cid)
    shutil.rmtree(chat.store.folder(cid), ignore_errors=True)
    if chat.settings().get("current") == cid:
        chat.choose(None)
    return _ok(conversations=chat.listing(), current=chat.current())
