"""What a study remembers beside its questions, as the page and the assistant read and write it.

    card(notebook_id)            the study in one small view (its objective, decisions, lessons, notebooks, warnings)
    told(notebook_id)            the same in a few lines for the assistant's outline, None while there is nothing
    say(notebook_id, do, ...)    write one thing down

What may be written by whom is decided here, by code:

    objective                a person, on the page only
    decide, reverse, learn   a person or the assistant, each with its reason; the record says who
    remember, patients       the assistant only with the person's own words, quoted from this conversation: a note
                             follows the person into every notebook, and who a patient is decides what counts as proof.
                             Text the assistant read somewhere can therefore never write either.

Notes about the person are the engine's one memory (`plexora.intelligence.memory`), one set for every notebook. The
rest is the study's record (`study.store_of`).
"""

from __future__ import annotations

import logging

from plexora.plugins.scimap.server.adapter import RunError

log = logging.getLogger("plexora.scimap.notes")

#: How two notebooks' patients relate, in a person's words, and the record's.
PATIENTS = {"same": "matched_patient", "some": "partially_matched", "different": "independent_cohort",
            "sections": "serial_section"}
PATIENTS_SAID = {**{v: k for k, v in PATIENTS.items()}, "matched_same_specimen": "same", "similar_cohort": "different"}
#: Words a quote of the person needs: fewer are found in anything.
QUOTE_WORDS = 3
TOLD = 5
DOES = ("decide", "reverse", "learn", "settle", "remember", "forget", "patients")


def _person(by) -> bool:
    return (by or {}).get("kind", "person") == "person"


def _actor(by) -> dict:
    from plexora.plugins.scimap.server import record

    return record._actor(by)  # noqa: SLF001


def _bad(message):
    return RunError("invalid_input", message)


def _text(value, what, most=1000) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise _bad(f"Say {what}.")
    return text[:most]


def quoted(quote, said) -> bool:
    """Whether the person wrote these words in this conversation."""
    from scimappro.catalog import claims as _claims

    quoteFound = _claims.quoteFound

    return len(str(quote or "").split()) >= QUOTE_WORDS and any(quoteFound(quote, line) for line in said or ())


def _held(notebook_id, make=False):
    from plexora.plugins.scimap.server import store, study

    if not study.available():
        if make:
            raise RunError("not_available", "This SCIMAP Pro is too old to keep a study.")
        return None
    if make and not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    study_id = study.ensure(notebook_id) if make else study.of(notebook_id)
    return study.store_of(study_id) if study_id else None


# -- reading -------------------------------------------------------------------------------------


def card(notebook_id) -> dict:
    from plexora.plugins.scimap.server import designcheck, study

    out = {"study": None, "objective": None, "decisions": [], "lessons": [], "patients": [], "people": people(),
           "design": designcheck.of(notebook_id), "available": study.available()}
    held = _held(notebook_id)
    if held is None:
        return out
    from plexora.intelligence.record import study as research

    said = _looked(held, research.card(held))
    return {**out, "study": study.get(study.of(notebook_id)), **{k: said[k] for k in ("objective", "decisions", "lessons")},
            "patients": _patients(notebook_id, held)}


def _looked(held, said) -> dict:
    """The card with "Needs another look" on each decision and lesson whose result went out of date since
    (`record.lookagain`): the reason under `look_again`. Nothing is rewritten; the mark goes when the result counts again."""
    from plexora.intelligence.record import lookagain

    try:
        for key in ("decisions", "lessons"):
            for row in said.get(key) or ():
                row.update(lookagain.of(held, held.node(row["id"])))
    except Exception:  # noqa: BLE001 -- the card shows without the marks
        log.warning("the look-again marks were not read", exc_info=True)
    return said


def _patients(notebook_id, held) -> list:
    """How this notebook's patients relate to those of the study's others: `[{notebook, title, patients, said_by}]`,
    `patients` None where nobody has said and nothing shows it."""
    from plexora.plugins.scimap.server import door, study

    mine, out = door.dataset_of(notebook_id), []
    for other in study.get(study.of(notebook_id))["notebooks"]:
        if other["id"] == notebook_id:
            continue
        found = held.relationship(mine, door.dataset_of(other["id"])) or {}
        out.append({"notebook": other["id"], "title": other["title"], "patients": PATIENTS_SAID.get(found.get("matchedness")),
                    "said_by": "person" if found.get("basis") == "declared" else "data" if found else None})
    return out


def people() -> list:
    """The notes about the person, newest first."""
    try:
        from plexora.intelligence import memory as _memory

        return [{k: n.get(k) for k in ("id", "type", "title", "text", "why", "how_to_apply", "created_at")}
                for n in _memory.list_notes() if n.get("type") != "study"]
    except Exception:  # noqa: BLE001 -- a SCIMAP Pro without notes
        return []


def person_index() -> str:
    """What the assistant is told of the person's notes, "" when there is none. It changes when one is written."""
    held = people()
    lines = [f"- {n['title']} ({n['id']}): {n['how_to_apply'] or n['text'][:160]}" for n in held[:20]]
    return "\n".join(lines)


def told(notebook_id) -> dict | None:
    """The study for the assistant's outline: only what there is, in as few words."""
    from plexora.plugins.scimap.server import study

    held = _held(notebook_id)
    if held is None:
        return None
    from plexora.intelligence.record import study as research

    said = _looked(held, research.card(held))
    out = {}
    if said["objective"]:
        out["objective"] = said["objective"]["text"]
    made = [d for d in said["decisions"] if d["state"] != "reversed"][-TOLD:]
    if made:
        out["decided"] = [f"{d['text']} ({d['id']})" + (f": {d['why']}" if d.get("why") else "")
                          + (f" [Needs another look: {d['look_again']}]" if d.get("look_again") else "") for d in made]
    if said["lessons"]:
        out["did_not_work"] = [n["text"] + (f" ({n['applies']})" if n.get("applies") else "")
                               + (f" [Needs another look: {n['look_again']}]" if n.get("look_again") else "")
                               for n in said["lessons"][-TOLD:]]
    others = [o for o in study.get(study.of(notebook_id))["notebooks"] if o["id"] != notebook_id]
    if others:
        out["also_in_this_study"] = [f"{p['title']}: " + ({"same": "the same patients", "some": "some of the same patients",
                                                           "different": "other patients",
                                                           "sections": "sections of the same blocks"}.get(p["patients"])
                                                          or "whether they are the same patients is not known")
                                     for p in _patients(notebook_id, held)]
    return out or None


# -- writing -------------------------------------------------------------------------------------


def objective(notebook_id, text, *, why="", success="") -> dict:
    """What the study is for: a person's to say, from the page."""
    from plexora.intelligence.record import study as research

    return _asked(research.setObjective, _held(notebook_id, make=True), _text(text, "what the study is for"), by="user",
                  why=str(why or ""), success=str(success or ""))


def _asked(fn, *args, **kw):
    from plexora.intelligence.record.actions import ActionError

    try:
        return fn(*args, **kw)
    except (ActionError, ValueError, PermissionError) as exc:
        text = str(exc)
        raise _bad(text[:1].upper() + text[1:] + ("" if text.endswith((".", "?")) else ".")) from None


def say(notebook_id, do, *, text=None, why=None, instead=(), id=None, applies=None, quote=None, notebook=None,  # noqa: A002
        patients=None, title=None, by=None, said=()) -> dict:
    """One thing written down. `by`: who says so; `said`: what the person wrote in the conversation it comes from."""
    from plexora.intelligence.record import study as research

    if do not in DOES:
        raise _bad(f"do is one of {', '.join(DOES)}.")
    mine = _person(by)
    if do in ("remember", "patients") and not mine and not quoted(quote, said):
        raise _bad("Only the person can say this. Give `quote`: their own words from this conversation, at least "
                   f"{QUOTE_WORDS} of them. If they did not say it, leave it out.")
    if do == "remember":
        return _remember(text, title, why)
    if do == "forget":
        return _forget(id)
    if do == "settle":
        return _settle(notebook_id, id, _text(text, "what it turned out to be"), by)
    held = _held(notebook_id, make=True)
    if do == "decide":
        return _asked(research.decide, held, _text(text, "what was decided"), why=_text(why, "why it was decided"),
                      instead=[i for i in instead or () if str(i).strip()], by=_actor(by))
    if do == "reverse":
        return _asked(research.reverse, held, str(id or ""), why=_text(why, "why it no longer holds"), by=_actor(by))
    if do == "learn":
        return _asked(research.learn, held, _text(text, "what did not work"), applies=str(applies or ""), by=_actor(by))
    return _relate(notebook_id, held, notebook, patients)


def _settle(notebook_id, id_, text, by) -> dict:
    """Something noticed in the data, looked at: it is not said again with every result that rests on it."""
    from plexora.plugins.scimap.server import notebooks, questions, secondlook

    known = {d["id"]: d["seen"] for d in secondlook.everywhere(notebook_id)["doubts"]}
    if id_ not in known:
        raise _bad(f"`id` is one of what is noticed now: {', '.join(known)}." if known else "Nothing noticed is open.")
    notebooks.apply_ops(notebook_id, [{"op": "settle_doubt", "id": id_, "seen": known[id_], "text": text, "by": by or {}}])
    # What it held down is let go of as the questions are read: the answer then says what the page says.
    ids = {c["hypothesis"] for c in questions.load(notebook_id)["critiques"] if c.get("doubt") == id_}
    claims = [{"text": h["text"], "verdict": h["word"], "why": h["said"]} for q in questions.ledger(notebook_id)["questions"]
              for h in q["hypotheses"] if h["id"] in ids] if ids else []
    return {"id": id_, "settled": text, **({"claims_now": claims} if claims else {})}


def _remember(text, title, why) -> dict:
    from plexora.intelligence import memory as _memory

    text = _text(text, "what to remember", 600)
    title = " ".join(str(title or "").split()) or text
    title = title if len(title) <= _memory.TITLE_CHARS else title[:_memory.TITLE_CHARS - 1].rstrip() + "\u2026"
    same = next((n for n in people() if n["text"].casefold() == text.casefold()), None)
    if same:
        return {"id": same["id"], "new": False}
    made = _asked(_memory.remember, type="preference", title=title, text=text, why=str(why or "")[:200])
    return {"id": made["id"], "new": True}


def _forget(id_) -> dict:
    from plexora.intelligence import memory as _memory

    if id_ not in {n["id"] for n in people()} or not _memory.forget(id_):
        raise _bad("There is no such note. The outline lists the notes with their ids.")
    return {"id": id_, "forgotten": True}


def _relate(notebook_id, held, other, patients) -> dict:
    """Whether another notebook of the study holds the same patients. Results of the same people never count twice."""
    from plexora.intelligence.record import actions, cohorts, mapping, propagate

    from plexora.plugins.scimap.server import door, study

    if patients not in PATIENTS:
        raise _bad(f"patients is one of {', '.join(PATIENTS)}.")
    wanted = str(other or "").strip()
    theirs = [n for n in study.get(study.of(notebook_id))["notebooks"] if n["id"] != notebook_id]
    found = [n for n in theirs if wanted == n["id"] or wanted.casefold() == n["title"].casefold()]
    if len(found) != 1:
        names = ", ".join(f"{n['title']} ({n['id']})" for n in theirs)
        raise _bad(f"Name one other notebook of this study: {names}." if names else
                   "This study has no other notebook to compare patients with.")
    a, b = door.dataset_of(notebook_id), door.dataset_of(found[0]["id"])

    def work(tx):
        for one, dataset in ((notebook_id, a), (found[0]["id"], b)):
            if tx.cohort(dataset) is None:
                cohorts.register(tx, dataset, door.vocabulary(one))
        _row, diff = actions.relateCohorts(tx, a, b, PATIENTS[patients], by=_actor(None),
                                           aliasesFor=lambda claim: mapping.aliasesFor(tx, claim))
        because = {"kind": "cohort", "matchedness": PATIENTS[patients]}
        propagate.finish(tx, diff, because, raiseConsults=False)
        return {"notebook": found[0]["id"], "patients": patients}

    made, _revision = _asked(held.transact, f"patients:{a}:{b}:{patients}:{held.revision()}", work, actor=_actor(None))
    return made


# -- as the assistant's tool ----------------------------------------------------------------------


def specs(Base, common, author) -> list:
    from typing import Literal

    from pydantic import Field

    class NoteInput(Base):
        notebook_id: str
        do: Literal["decide", "reverse", "learn", "settle", "remember", "forget", "patients"] = Field(description=(
            "decide: a choice the work now rests on (a cell type left out, a cutoff), with why. reverse: take a decision "
            "back (id, why). learn: an approach that did not work, so it is not tried again. settle: something `noticed` that you "
            "looked at (id), and what it turned out to be. remember: how this person "
            "wants to work, in every notebook. forget: remove such a note (id). patients: whether another notebook of the "
            "study holds the same patients."))
        text: str | None = Field(None, description="What was decided, learned or is to be remembered: one plain sentence.")
        why: str | None = Field(None, description="The reason. Needed to decide and to reverse.")
        instead: list[str] = Field(default_factory=list, description="With decide: what was turned down.")
        applies: str | None = Field(None, description="With learn: when it holds.")
        id: str | None = Field(None, description="With reverse, settle and forget: the id it is told with.")
        notebook: str | None = Field(None, description="With patients: the other notebook, by its title.")
        patients: Literal["same", "some", "different", "sections"] | None = None
        quote: str | None = Field(None, description="Needed for remember and patients: the person's own words from this "
                                                    "conversation that say so.")

    def note(call, inp):
        given = inp.model_dump()
        who = getattr(getattr(call, "session", None), "conversation", None) or {}
        said = who.get("said")
        return say(given.pop("notebook_id"), given.pop("do"), **given, by=author(call),
                   said=said() if callable(said) else ())

    return [{**common, "name": "scimap.study.note", "tool_name": "scimap_write_down",
             "purpose": "Write down for this study a decision with its reason or an approach that failed, or what the "
                        "person said about how they work or whose samples these are.",
             "permission": "reversible_write", "persistent": True, "input_model": NoteInput, "handler": note}]
