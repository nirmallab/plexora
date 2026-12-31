"""For you: what only the person can do, kept in the study's record as `task` nodes, and the approvals waiting in its
notebooks' conversations beside them.

    look        look at the tissue and say what it is ("Are these B cell areas follicles?")
    info        say something the data does not hold ("Which patients were treated before the biopsy?")
    experiment  a lab experiment, and its result when there is one
    approve     an approval the assistant asked for in a conversation (not stored here: read from the conversation)

The assistant asks with a tool (`specs`): what to do, why, the questions it holds up (`blocks`) and what each outcome
would change. A task is answered, can't be done, or set aside for later. An answer is told to the conversation that
asked, and a run that waited for it goes on (runs.after_task).

Public data larger than the size limit becomes a task when data can be downloaded (P4); not before.
"""

from __future__ import annotations

import hashlib
import re
import time

from plexora.plugins.scimap.server.adapter import RunError

KINDS = ("look", "info", "experiment", "choose")
DO = ("answer", "cant", "later", "open")
#: The words of each way a task ends, by kind.
CANT = {"look": "Can't tell", "info": "Not known", "experiment": "Can't be done", "choose": "You decide"}
#: A question with answers to choose from: how many it may offer. The page adds "Something else" itself.
CHOICES = (2, 5)
INFO_CHOICES = ("None", "Some", "Not known")
#: A choice that rules out the others ("None of them"): chosen alone, even where several may be chosen.
ALONE = re.compile(r"^(?:none(?: of (?:them|these|those|the above))?|neither(?: of (?:them|these))?|nothing|not known)\.?$",
                   re.I)
DONE_SHOWN = 20


def _held(notebook_id):
    from plexora.plugins.scimap.server import study

    if not study.available():
        raise RunError("not_available", "This SCIMAP Pro keeps no study record.")
    return study.store_of(study.ensure(notebook_id))


def _id(notebook_id, title) -> str:
    return "tk_" + hashlib.sha1(f"{notebook_id}\n{' '.join(title.casefold().split())}".encode()).hexdigest()[:12]


def ask(notebook_id, kind, title, why, *, detail=None, blocks=(), outcomes=(), choices=(), several=False,
        by=None) -> dict:
    """A task for the person. The same task asked again (same notebook, same words) is the one already there."""
    from plexora.plugins.scimap.server import questions

    if kind not in KINDS:
        raise RunError("invalid_input", f"A task is one of {', '.join(KINDS)}.")
    title = " ".join(str(title or "").split())[:200]
    why = " ".join(str(why or "").split())[:400]
    if not title or not why:
        raise RunError("invalid_input", "A task needs what to do and why.")
    known = {q["id"] for q in questions.load(notebook_id)["questions"]}
    offered = list(dict.fromkeys(" ".join(str(c).split())[:60] for c in choices or () if str(c).strip()))
    if kind == "choose" and not CHOICES[0] <= len(offered) <= CHOICES[1]:
        raise RunError("invalid_input", f"A question to choose from gives {CHOICES[0]} to {CHOICES[1]} `choices`, each a "
                                        "few words. The person can always say something else.")
    props = {"notebook": notebook_id, "detail": " ".join(str(detail or "").split())[:300] or None,
             "blocks": [b for b in dict.fromkeys(blocks or ()) if b in known],
             "outcomes": [[str(o.get("if") or "")[:60 if kind == "choose" else 40], str(o.get("then") or "")[:160]]
                          for o in outcomes or ()
                          if isinstance(o, dict) and o.get("if") and o.get("then")][:CHOICES[1] if kind == "choose" else 3],
             "choices": offered[:6] or (list(INFO_CHOICES) if kind == "info" else []),
             "several": bool(several) and kind == "choose",
             "conversation": (by or {}).get("conversation"), "asked_at": time.time(), "answer": None}
    node_id = _id(notebook_id, title)
    held = _held(notebook_id)
    if held.node(node_id) is not None:
        return {"task": node_id, "existing": True}
    who = by or {}
    actor = {"kind": "person", "name": "user"} if who.get("kind") == "person" else \
        {"kind": "model", "name": "assistant", **({"conversation": who["conversation"]} if who.get("conversation") else {})}

    def write(tx):
        tx.emit("task.created", {"id": node_id, "type": "task", "kind": kind, "title": title, "text": why,
                                 "state": "open", "props": props, "by": actor})

    held.transact(f"task:{node_id}", write, actor=actor)
    return {"task": node_id, "existing": False}


def _notebooks(notebook_id) -> list:
    from plexora.plugins.scimap.server import study

    found = study.of(notebook_id)
    return [n["id"] for n in study.get(found)["notebooks"]] if found else [notebook_id]


def _row(node, titles, asked) -> dict:
    props = node.get("props") or {}
    blocks = [q for q in props.get("blocks") or () if q in asked]
    return {"id": node["id"], "kind": node["kind"], "title": node["title"], "why": node.get("text"),
            "state": node["state"], "detail": props.get("detail"), "outcomes": props.get("outcomes") or [],
            "choices": props.get("choices") or [], "several": bool(props.get("several")), "blocks": blocks, "waiting": len(blocks), "answer": props.get("answer"),
            "notebook": props.get("notebook"), "in": titles.get(props.get("notebook")), "at": props.get("asked_at"),
            "answered_at": props.get("answered_at"), "cant": CANT.get(node["kind"])}


def _approvals(notebook_id) -> list:
    """The approvals waiting in this notebook's conversations, as tasks."""
    from plexora.plugins.scimap.server import assistant

    if not assistant.exists(notebook_id):
        return []
    chat = assistant.service(notebook_id)
    out = []
    for row in chat.listing():
        control = chat.store.control(row["id"])
        for a in (control.get("approvals") or {}).values():
            if a.get("status") != "pending":
                continue
            out.append({"id": a["approval_id"], "kind": "approve", "title": a.get("purpose") or "It asks before it goes on",
                        "why": f"In the conversation \u201c{row['title']}\u201d. Nothing else waits on it there.",
                        "state": "open", "detail": None, "outcomes": [], "choices": [], "several": False, "blocks": [],
                        "waiting": 0,
                        "answer": None, "notebook": notebook_id, "in": None, "at": a.get("created_at"),
                        "conversation": row["id"], "cant": None})
    return out


def listing(notebook_id) -> dict:
    """`{open, done}`: every open task of the study, the ones that hold up the most first, then the approvals here;
    the ones answered, newest first."""
    from plexora.plugins.scimap.server import questions, store, study

    if not study.available():
        return {"open": _approvals(notebook_id), "done": [], "done_count": 0}
    mine = _notebooks(notebook_id)
    titles, asked = {}, set()
    for one in mine:
        try:
            titles[one] = store.load(one).get("title")
            asked |= {q["id"] for q in questions.ledger(one)["questions"] if not _settled(q)}
        except Exception:  # noqa: BLE001 -- a notebook that cannot be read leaves its tasks shown
            continue
    rows = [_row(n, titles, asked) for n in _held(notebook_id).nodes("task")
            if (n.get("props") or {}).get("notebook") in mine]
    open_ = sorted((r for r in rows if r["state"] == "open"), key=lambda r: (-r["waiting"], r["at"] or 0))
    later = [r for r in rows if r["state"] == "later"]
    done = sorted((r for r in rows if r["state"] in ("done", "cant")), key=lambda r: -(r["answered_at"] or 0))
    return {"open": [*_approvals(notebook_id), *open_, *later], "done": done[:DONE_SHOWN], "done_count": len(done)}


def _settled(q) -> bool:
    from plexora.plugins.scimap.server import runs

    return runs._settled(q)  # noqa: SLF001


def count(notebook_id) -> int:
    """How many tasks of the study wait for the person, and approvals here: the message box's chip."""
    from plexora.plugins.scimap.server import study

    waiting = len(_approvals(notebook_id))
    if study.available() and study.of(notebook_id):
        mine = set(_notebooks(notebook_id))
        waiting += sum(1 for n in _held(notebook_id).nodes("task")
                       if n["state"] == "open" and (n.get("props") or {}).get("notebook") in mine)
    return waiting


def blocked(notebook_id) -> set:
    """The question ids an open task holds up."""
    from plexora.plugins.scimap.server import study

    if not study.available():
        return set()
    return {q for n in _held(notebook_id).nodes("task") if n["state"] == "open"
            for q in (n.get("props") or {}).get("blocks") or ()}


def alone(choice) -> bool:
    """Whether a choice rules out the others ("None of them")."""
    return bool(ALONE.match(" ".join(str(choice or "").split())))


def answer(notebook_id, task_id, do, value=None) -> dict:
    """The person's answer (`do` answer, with `value`), or can't (`cant`), or later (`later`), or open again (`open`)."""
    from plexora.plugins.scimap.server import assistant, runs

    if do not in DO:
        raise RunError("invalid_input", "A task is answered, can't be done, set aside or opened again.")
    held = _held(notebook_id)
    node = held.node(task_id)
    if node is None or node.get("type", "task") != "task":
        raise RunError("invalid_input", "That task is no longer here.")
    said = value if isinstance(value, (str, list)) else None
    if isinstance(said, str):
        said = " ".join(said.split())[:1000]
    if isinstance(said, list):
        said = [" ".join(str(v).split())[:300] for v in said if str(v).strip()][:CHOICES[1] + 1]
        if not (node.get("props") or {}).get("several"):
            said = said[0] if said else None    # one answer was asked for
        elif len(said) > 1 and any(alone(v) for v in said):
            raise RunError("invalid_input", f"\u201c{next(v for v in said if alone(v))}\u201d goes alone: untick the others.")
    if do == "answer" and not said:
        raise RunError("invalid_input", "Say the answer first.")
    props = dict(node.get("props") or {})
    state = {"answer": "done", "cant": "cant", "later": "later", "open": "open"}[do]
    props.update(answer=said if do == "answer" else CANT.get(node["kind"]) if do == "cant" else None,
                 answered_at=time.time() if do in ("answer", "cant") else None)

    def write(tx):
        tx.emit("node.updated", {"id": task_id, "fields": {"state": state, "props": props}})

    held.transact(f"task:{task_id}:{do}:{time.time()}", write, actor={"kind": "person", "name": "user"})
    told = props.get("answer")
    cid = props.get("conversation")
    if told and cid and assistant.exists(props.get("notebook") or notebook_id):
        chat = assistant.service(props.get("notebook") or notebook_id)
        if chat.store.exists(cid):
            words = told if isinstance(told, str) else ", ".join(map(str, told))
            chat.note(cid, f"[The person answered your task \u201c{node['title']}\u201d: {words}]")
    if do in ("answer", "cant"):
        runs.after_task(props.get("notebook") or notebook_id)
    return {"task": task_id, "state": state}


def approve(notebook_id, conversation, approval, yes) -> dict:
    from plexora.plugins.scimap.server import assistant

    chat = assistant.service(notebook_id)
    if not chat.store.exists(conversation):
        raise RunError("invalid_input", "That conversation is no longer here.")
    return chat.approve(conversation, approval, bool(yes), by="notebook")


# -- as the assistant's tool ----------------------------------------------------------------------


def specs(Base, common, author) -> list:
    from typing import Literal

    from pydantic import Field

    class Outcome(Base):
        if_: str = Field(alias="if", description="One outcome, in two or three words: 'If yes', 'If present'.")
        then: str = Field(description="What it would change in the work, in one short sentence.")

    class TaskInput(Base):
        notebook_id: str
        kind: Literal["look", "info", "experiment", "choose"] = Field(description=(
            "look: the person looks at the tissue in the viewer and says what it is. info: something about the samples "
            "or patients the data does not hold. experiment: a stain or assay the panel lacks. choose: a decision that "
            "is theirs, with 2 to 5 `choices`."))
        title: str = Field(description="What to do or answer, as a short question or instruction.")
        why: str = Field(description="Why it matters, in one plain sentence.")
        detail: str | None = Field(None, description="Where to look or what to give: '6 areas in 4 images'.")
        blocks: list[str] = Field(default_factory=list, description="The ids of the questions it holds up.")
        outcomes: list[Outcome] = Field(default_factory=list, description="At most two: what each answer would change. "
                                                                          "With choose: one for each choice, `if` its words.")
        choices: list[str] = Field(default_factory=list, description="With info or choose: the answers to choose from.")
        several: bool = Field(False, description="With choose: more than one may be chosen.")

    def task(call, inp):
        given = inp.model_dump(by_alias=True)
        return ask(given.pop("notebook_id"), given.pop("kind"), given.pop("title"), given.pop("why"),
                   detail=given.get("detail"), blocks=given.get("blocks"), outcomes=given.get("outcomes"),
                   choices=given.get("choices"), several=given.get("several"), by=author(call))

    return [{**common, "name": "scimap.task.ask", "tool_name": "scimap_ask_person",
             "purpose": "Leave the person a task only they can do: look at the tissue, give information the data does "
                        "not hold, run an experiment, or choose among answers. Use it instead of asking in the answer when the work can go on "
                        "without it; name the questions it holds up.",
             "permission": "reversible_write", "persistent": True, "input_model": TaskInput, "handler": task}]
