"""The critic, for a notebook: a second model that argues against one claim from its record.

The engine decides when a claim is worth it (`plexora.intelligence.critic.gates`), builds what the critic sees
(`brief`: the claim, its results, the design; never the conversation) and checks what comes back (`rivals`). This
module is the notebook's side: the switch, the tools the critic may name, the paid call and where its objections
are read.

    on(notebook_id)                  the switch; off unless a person turned it on
    settle(held)                     by code, free: objections answered by runs since made let go or stand
    argue(notebook_id, hypothesis)   one call when the claim is due; None when it is not
    of(notebook_id, hypothesis)      the objections, for the page and the assistant

Off by default: whether a critic pays for itself is what the benchmark measures (arms A2 to A4).
"""

from __future__ import annotations

import logging
import time

log = logging.getLogger(__name__)

JOB = "critic"
#: Statuses of a hypothesis the notebook's own checks already hold down: the reader is told that anyway.
_CAPPED = ("too_little", "untested", "failed", "gone", "running", "outdated", "rejected")


def on(notebook_id) -> bool:
    from plexora.plugins.scimap.server import jobs

    study_id = jobs._study(notebook_id)  # noqa: SLF001
    if study_id is None:
        return False
    kept = jobs._read(study_id)  # noqa: SLF001
    return bool(kept["on"]) and bool(kept["jobs"].get(JOB, False))


def settle(held) -> None:
    """Called when the record is brought up to date. Never stops it."""
    try:
        from plexora.intelligence.critic import rivals

        rivals.settle(held)
    except Exception:  # noqa: BLE001 -- the record stands without it
        log.warning("the critic's objections were not settled", exc_info=True)


def _held(notebook_id):
    from plexora.plugins.scimap.server import record

    return record._held(notebook_id)  # noqa: SLF001


def tools(notebook_id) -> list:
    """The steps that can run on this data now, as the critic may name them: `{name, function, does, settings}`.
    `function` is the name a result is recorded under, so a later run is recognized as the one asked for."""
    from plexora.plugins.scimap.server import agentsteps, registry, tools as forms

    try:
        ready = agentsteps.outline(notebook_id).get("ready") or ()
    except Exception:  # noqa: BLE001 -- with no list the critic names no run
        return []
    out = []
    for tool_id in ready:
        form = forms.TOOLS.get(tool_id) or {}
        call = form.get("call")
        if not call:
            continue
        try:
            fields = [f["name"] for f in registry.record(tool_id).get("parameters") or () if f.get("name")]
        except Exception:  # noqa: BLE001
            fields = None
        out.append({"name": tool_id, "function": call, "does": form.get("summary") or form.get("name") or "",
                    "settings": fields})
    return out


def _ask(notebook_id, packet) -> tuple:
    """`(answer, model, credits)`: one call, as the ideas are asked for."""
    from plexora.plugins.scimap.server import ideas

    calls = ideas._Calls(notebook_id, int(time.time()))  # noqa: SLF001
    said = calls.ask("chat.critic", packet["system"], packet["user"], packet["schema"], packet["max_tokens"],
                     capability="text_reasoning")
    served = calls.served[-1] if calls.served else {}
    return said, served.get("model"), served.get("credits") or 0


def argue(notebook_id, hypothesis_id, *, entering_summary=False, ask=None) -> dict | None:
    """Argue against one hypothesis when it is due. `{objections: [...], credits}`, or None when the switch is
    off, the claim is not due, or the call failed (a critic never stops an answer). Not due while its word
    (`belief.shown.word`) says the data cannot speak to it yet. `ask(notebook_id, packet) -> (answer, model, credits)` for tests."""
    from plexora.intelligence.belief import shown
    from plexora.intelligence.critic import brief as briefs, gates, rivals

    if not on(notebook_id):
        return None
    held = _held(notebook_id)
    if held is None:
        return None
    claim = held.claim(hypothesis_id)
    if claim is None:
        return None
    assessment = held.assessment(claim["id"], claim.get("scope_fp"))
    said = shown.word(held, claim["id"])
    if not gates.due(claim, assessment, entering_summary=entering_summary, capped_by_code=said in _CAPPED, word=said):
        return None
    started = time.time()
    try:
        offered = tools(notebook_id)
        seen = briefs.brief(held, claim["id"], profile=_profile(notebook_id))
        packet = rivals.packet(seen, offered)
        answer, model, credits = (ask or _ask)(notebook_id, packet)
        again = rivals.problems(answer, tools=offered, claim=seen)
        if again:
            packet = {**packet, "user": packet["user"] + "\n\nNot accepted, say it again once:\n"
                      + "\n".join(f"- objection {r['index']}: {r['message']}" for r in again)}
            answer, model, more = (ask or _ask)(notebook_id, packet)
            credits += more
        kept, _refused = rivals.accept(answer, tools=offered, claim=seen)
        made = rivals.record(held, claim["id"], kept, by={"kind": "model", "name": str(model or "critic")})
    except Exception:  # noqa: BLE001 -- no critic is not a failed answer
        log.warning("the critic did not answer for %s", hypothesis_id, exc_info=True)
        return None
    _spent(notebook_id, credits)
    _ledger(notebook_id, hypothesis_id, credits, started, made)
    return {"objections": made.get("objections") or [], "credits": credits}


def _ledger(notebook_id, hypothesis_id, credits, started, made) -> None:
    """The critic's call as a move of the study's ledger, so cost by role counts it."""
    from plexora.plugins.scimap.server import learning

    took = round(time.time() - started, 1)
    learning.note_move(notebook_id, {"id": f"critic_{hypothesis_id}", "conversation": None, "moves": []}, {
        "at": time.time(), "kind": "critic", "by": "critic", "question": None, "seconds": took,
        "credits": round(float(credits or 0), 2), "text": f"Argued against {hypothesis_id}", "step_ids": [],
        "ended": "done", "changed": bool(made.get("objections"))})


def _profile(notebook_id) -> dict | None:
    try:
        from plexora.plugins.scimap.server import profile

        return profile.of(notebook_id)
    except Exception:  # noqa: BLE001 -- the critic reads the claim without it
        return None


def _spent(notebook_id, credits) -> None:
    if not credits:
        return
    try:
        from plexora.plugins.scimap.server import jobs

        study_id = jobs._study(notebook_id)  # noqa: SLF001
        if study_id is not None:
            jobs._change(study_id, lambda kept: kept["ledger"].append(  # noqa: SLF001
                {"at": time.time(), "job": JOB, "notebook": notebook_id, "credits": credits}))
    except Exception:  # noqa: BLE001
        log.warning("the critic's cost was not written down", exc_info=True)


def of(notebook_id, hypothesis_id, held=None) -> list:
    """The critic's objections to a hypothesis, as the page lists objections: `{id, text, state, note, by,
    rule_out, limits}`. `note`: what the objection predicts that the claim does not."""
    from plexora.intelligence.critic import rivals

    held = held if held is not None else _held(notebook_id)
    if held is None:
        return []
    try:
        found = rivals.of(held, hypothesis_id)
    except Exception:  # noqa: BLE001
        return []
    return [{"id": o["id"], "text": o["says"], "state": o["state"], "note": o.get("predicts"), "by": "critic",
             "rule_out": o.get("rule_out"), "limits": o.get("limits"), "answer": o.get("answer")} for o in found]
