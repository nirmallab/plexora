"""What a study remembers beside its questions, as the page and the assistant read and write it.

    card(notebook_id)            the study in one small view (its objective, decisions, lessons, notebooks, warnings)
    told(notebook_id)            the same in a few lines for the assistant's outline, None while there is nothing
    say(notebook_id, do, ...)    write one thing down

What may be written by whom is decided here, by code:

    objective                a person, on the page only
    decide, reverse, learn   a person or the assistant, each with its reason; the record says who
    remember, patients,      the assistant only with the person's own words, quoted from this conversation: a note is
    design                   taken as said by them, and who a patient is, or which column is a batch, decides what counts
                             as proof. Text the assistant read somewhere can therefore never write any of them.
                             `design` is kept where the study card keeps it (`profile.correct`): one store, and the
                             card shows it as what the person said.

Notes are the engine's one memory (`plexora.intelligence.memory`). Each keeps how far it reaches: what was said about
the data stays with its study (`workspace_id`), how the person wants to work goes with them everywhere. "Here these
are normal crypts", said about one study, was once told to the assistant about another one's images (2026-12-31), so the
study is what a note is for unless it is said otherwise, and a note naming this data is never about every study. Only
the person widens one (`widen`). The rest is the study's record (`study.store_of`).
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
#: What a note is about: this study's data, or how the person wants to work.
ABOUT = ("data", "work")
DOES = ("decide", "reverse", "learn", "settle", "remember", "forget", "patients", "design")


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


def about_data(notebook_id) -> list:
    """What the person said about this study's data, newest first: never another study's."""
    from plexora.plugins.scimap.server import study

    try:
        from plexora.intelligence import memory as _memory

        mine = study.of(notebook_id)
        return [{k: n.get(k) for k in ("id", "type", "title", "text", "why", "how_to_apply", "created_at")}
                for n in _memory.list_notes(workspace=mine) if n.get("type") == "study"] if mine else []
    except Exception:  # noqa: BLE001 -- told without them
        return []


def _index(held) -> str:
    def line(n):
        # A title nobody gave is the text's own beginning: said once.
        if not n["how_to_apply"] and n["text"].startswith(n["title"].rstrip("\u2026")):
            return f"- {n['text'][:240]} ({n['id']})"
        return f"- {n['title']} ({n['id']}): {n['how_to_apply'] or n['text'][:160]}"

    return "\n".join(line(n) for n in held[:20])


def person_index() -> str:
    """What the assistant is told of the person's notes, "" when there is none. It changes when one is written."""
    return _index(people())


def data_index(notebook_id) -> str:
    """The same of what they said about this study's data."""
    return _index(about_data(notebook_id))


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
    # What a person put right is no failed approach, and is not told as one.
    for name, kept in (("did_not_work", [n for n in said["lessons"] if n.get("kind") != "corrected"]),
                       ("person_corrected", [n for n in said["lessons"] if n.get("kind") == "corrected"])):
        if kept:
            out[name] = [n["text"] + (f" ({n['applies']})" if n.get("applies") else "")
                         + (f" [Needs another look: {n['look_again']}]" if n.get("look_again") else "")
                         for n in kept[-TOLD:]]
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
        patients=None, title=None, about=None, unit=None, batches=None, not_batches=None, by=None, said=()) -> dict:
    """One thing written down. `by`: who says so; `said`: what the person wrote in the conversation it comes from."""
    from plexora.intelligence.record import study as research

    if do not in DOES:
        raise _bad(f"do is one of {', '.join(DOES)}.")
    mine = _person(by)
    if do in ("remember", "patients", "design") and not mine and not quoted(quote, said):
        raise _bad("Only the person can say this. Give `quote`: their own words from this conversation, at least "
                   f"{QUOTE_WORDS} of them. If they did not say it, leave it out.")
    if do == "remember":
        return _remember(notebook_id, text, title, why, about, f"{text or ''} {quote or ''}")
    if do == "forget":
        return _forget(notebook_id, id)
    if do == "design":
        return _design(notebook_id, unit, batches, not_batches, quote)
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


def _design(notebook_id, unit, batches, not_batches, quote) -> dict:
    """What the person said of the samples' design, kept as the study card keeps it: the column that names the patient
    (`unit`), columns that are batches (added to the card's list) and columns that are not (taken off it). A list leaves
    out what it does not name: once there is one, a column that is not on it is read as no batch, so the reply names the
    columns that lost their hold that way."""
    from plexora.plugins.scimap.server import designcheck, profile, store, tools

    known = profile._sample_columns(notebook_id)  # noqa: SLF001

    def column(name):
        found = known.get(str(name).strip().casefold())
        if found is None:
            raise _bad(f"No sample column is called {name}. " + (
                "The sample columns: " + ", ".join(map(str, known.values())) + "." if known else "The samples have no details yet."))
        return found

    add, drop = [column(c) for c in batches or ()], [column(c) for c in not_batches or ()]
    if set(add) & set(drop):
        raise _bad(f"{sorted(set(add) & set(drop))[0]} is in both batches and not_batches.")
    value = {"unit": column(unit)} if str(unit or "").strip() else {}
    before = designcheck.declared(notebook_id)
    if add or drop:
        value["batches"] = [c for c in dict.fromkeys([*(before.get("batches") or ()), *add]) if c not in drop]
    if not value:
        raise _bad("Say which column: `unit` for the patient, `batches` or `not_batches`.")
    _held(notebook_id, make=True)
    if profile.of(notebook_id) is None:
        raise _bad("This study has no card to keep it on yet.")
    _asked(profile.correct, notebook_id, "design", value, why="Said in chat: " + " ".join(str(quote or "").split()))
    now = designcheck.declared(notebook_id)
    rows = tools._sample_rows(store.load(notebook_id))  # noqa: SLF001
    held = designcheck.warnings(rows, now)
    out = {k: now[k] for k in ("unit", "batches") if k in now}
    out["design"] = [w["text"] for w in held if w["level"] in ("high", "medium")]
    # What the list decided without naming it: a pair held while nobody had said, and not held now.
    was = {frozenset(w["columns"]) for w in designcheck.warnings(rows, before) if (w["id"], w["level"]) == ("same_split", "medium")}
    lifted = [w["columns"] for w in held if (w["id"], w["level"]) == ("same_split", "low") and frozenset(w["columns"]) in was
              and not set(w["columns"]) & set(drop)]
    if lifted:
        out["not_a_batch_by_this_list"] = lifted
    return out


def _settle(notebook_id, id_, text, by) -> dict:
    """Something noticed in the data, looked at: it is not said again with every result that rests on it."""
    from plexora.plugins.scimap.server import notebooks, secondlook

    known = {d["id"]: d["seen"] for d in secondlook.everywhere(notebook_id)["doubts"]}
    if id_ not in known:
        raise _bad(f"`id` is one of what is noticed now: {', '.join(known)}." if known else "Nothing noticed is open.")
    notebooks.apply_ops(notebook_id, [{"op": "settle_doubt", "id": id_, "seen": known[id_], "text": text, "by": by or {}}])
    return {"id": id_, "settled": text}


def _names_this_data(notebook_id, text) -> bool:
    """Whether a note speaks of what this data holds by name: a marker, a cell type, an image, a group."""
    from plexora.plugins.scimap.server import asked, door

    try:
        held = door.vocabulary(notebook_id)
    except Exception:  # noqa: BLE001 -- the data unreadable now: its names cannot be looked for
        return False
    names = {str(v) for v in [*held["markers"], *held["sample_ids"], *(v for vs in held["levels"].values() for v in vs)]}
    # A number, a letter or a yes names nothing by itself.
    return bool(asked.named_in(text, sorted(n for n in names if len(n) > 1 and not n.replace(".", "").isdigit()
                                            and n.casefold() not in ("yes", "no", "true", "false", "none", "other"))))


def _remember(notebook_id, text, title, why, about, words) -> dict:
    from plexora.intelligence import memory as _memory

    from plexora.plugins.scimap.server import study

    if about not in (None, *ABOUT):
        raise _bad(f"about is one of {', '.join(ABOUT)}.")
    text = _text(text, "what to remember", 600)
    title = " ".join(str(title or "").split()) or text
    title = title if len(title) <= _memory.TITLE_CHARS else title[:_memory.TITLE_CHARS - 1].rstrip() + "\u2026"
    everywhere = about == "work" and not _names_this_data(notebook_id, words)
    reach = {"kept_for": "every study" if everywhere else "this study"}
    same = next((n for n in [*people(), *([] if everywhere else about_data(notebook_id))]
                 if n["text"].casefold() == text.casefold()), None)
    if same:
        return {"id": same["id"], "new": False, "kept_for": "this study" if same["type"] == "study" else "every study"}
    if not everywhere:
        _held(notebook_id, make=True)
    made = _asked(_memory.remember, type="preference" if everywhere else "study", title=title, text=text,
                  why=str(why or "")[:200], workspace_id=None if everywhere else study.of(notebook_id))
    return {"id": made["id"], "new": True, **reach}


def widen(notebook_id, id_) -> dict:
    """A person says a note about this study's data holds wherever they work."""
    from plexora.intelligence import memory as _memory

    if id_ not in {n["id"] for n in about_data(notebook_id)}:
        raise _bad("There is no such note.")
    return _memory.rescope(id_)


def moved(before, now) -> None:
    """A study's notes go with its notebooks into another one (`study.join`), or with the study (`now` None)."""
    from plexora.intelligence import memory as _memory

    try:
        for n in _memory.list_notes(workspace=before):
            if n["type"] == "study":
                _memory.rescope(n["id"], workspace=now) if now else _memory.forget(n["id"])
    except Exception:  # noqa: BLE001 -- the study moves without them
        log.warning("the notes of study %s were not moved", before, exc_info=True)


def _forget(notebook_id, id_) -> dict:
    from plexora.intelligence import memory as _memory

    if id_ not in {n["id"] for n in [*people(), *about_data(notebook_id)]} or not _memory.forget(id_):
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

    from pydantic import Field, model_validator

    class NoteInput(Base):
        notebook_id: str
        do: Literal["decide", "reverse", "learn", "settle", "remember", "forget", "patients", "design"] = Field(description=(
            "decide: a choice the work now rests on (a cell type left out, a cutoff), with why. reverse: take a decision "
            "back (id, why). learn: an approach that did not work, so it is not tried again. settle: something `noticed` that you "
            "looked at (id), and what it turned out to be. remember: what the person told you to "
            "keep (say what it is `about`). forget: remove such a note (id). patients: whether another notebook of the "
            "study holds the same patients. design: what the person said a sample column is (`unit`, `batches`, "
            "`not_batches`), kept on the study card."))
        text: str | None = Field(None, description="What was decided, learned or is to be remembered: one plain sentence.")
        why: str | None = Field(None, description="The reason. Needed to decide and to reverse.")
        instead: list[str] = Field(default_factory=list, description="With decide: what was turned down.")
        applies: str | None = Field(None, description="With learn: when it holds.")
        about: Literal["data", "work"] | None = Field(None, description=(
            "With remember. data: about these cells, samples, markers or tissue, kept for this study alone (when not "
            "given). work: how they want answers written or steps set up, whatever the data, kept for every study."))
        id: str | None = Field(None, description="With reverse, settle and forget: the id it is told with.")
        notebook: str | None = Field(None, description="With patients: the other notebook, by its title.")
        patients: Literal["same", "some", "different", "sections"] | None = None
        unit: str | None = Field(None, description="With design: the sample column that names the patient (or animal, donor).")
        batches: list[str] | None = Field(None, max_length=20, description=(
            "With design: sample columns the person said are batches, added to those listed."))
        not_batches: list[str] | None = Field(None, max_length=20, description="With design: columns they said are no batch.")
        quote: str | None = Field(None, description="Needed for remember, patients and design: the person's own words from "
                                                    "this conversation that say so.")

        @model_validator(mode="before")
        @classmethod
        def _called(cls, given):
            """The name models reach for first; and words of the person's own, with nothing said of what to do with them,
            are to be remembered."""
            if not isinstance(given, dict):
                return given
            if "note" in given and not given.get("text"):
                given = {**{k: v for k, v in given.items() if k != "note"}, "text": given["note"]}
            if not given.get("do") and given.get("text") and given.get("quote"):
                given = {**given, "do": "remember"}
            return given

    def note(call, inp):
        given = inp.model_dump()
        who = getattr(getattr(call, "session", None), "conversation", None) or {}
        said = who.get("said")
        return say(given.pop("notebook_id"), given.pop("do"), **given, by=author(call),
                   said=said() if callable(said) else ())

    return [{**common, "name": "scimap.study.note", "tool_name": "scimap_write_down",
             "purpose": "Write down for this study a decision with its reason or an approach that failed, or what the "
                        "person said about this data, how they work, whose samples these are, or which sample column "
                        "is the patient or a batch.",
             "permission": "reversible_write", "persistent": True, "input_model": NoteInput, "handler": note}]
