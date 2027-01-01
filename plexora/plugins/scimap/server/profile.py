"""What this study is, for a notebook: the engine's profile (`plexora.intelligence.profile`) read from the
notebook's own data, sample table and objective, kept in the study's record, and corrected by a person.

    of(notebook_id)        the profile in force; None before the study has a record
    lines(notebook_id)     it in three lines, with what is not known here
    correct(...)           a person's word for one field, which wins from then on
    card(notebook_id)      the whole study in one bounded text, for a model call

Nothing here is worked out by a model, and nothing costs credits.
"""

from __future__ import annotations

import json
import logging
import re
import threading

log = logging.getLogger(__name__)

_lock = threading.RLock()
#: `{(record path, notebook): (what it was read from, profile)}`: read again only when the data or the samples moved.
_seen: dict = {}
MOST_GAPS = 3


def _store(notebook_id):
    from plexora.plugins.scimap.server import study

    if not study.available() or study.of(notebook_id) is None:
        return None
    return study.store_of(study.of(notebook_id))


def _markers():
    try:
        import biocognia_markers

        return biocognia_markers.load()
    except Exception:  # noqa: BLE001 -- the profile is read without the panel's meaning
        return None


def _inputs(notebook_id, held) -> tuple:
    from plexora.intelligence.record import study as studies

    from plexora.plugins.scimap.server import door, notebooks, store, tools

    document = store.load(notebook_id)
    facts = dict(door.vocabulary(notebook_id, "main", document))
    mode = (notebooks.work_of(document, None) or {}).get("data_mode")
    if mode in ("spot", "bin"):
        facts["resolution"] = mode
    samples = tools._sample_rows(document)  # noqa: SLF001
    objective = (studies.objective(held) or {}).get("text") or ""
    return facts, samples, objective


def of(notebook_id) -> dict | None:
    held = _store(notebook_id)
    if held is None:
        return None
    from plexora.intelligence.profile import store as profiles

    try:
        facts, samples, objective = _inputs(notebook_id, held)
        stamp = json.dumps([facts, samples, objective], sort_keys=True, default=str)
        key = (str(held.path), notebook_id)
        with _lock:
            if _seen.get(key, (None,))[0] != stamp:
                _seen[key] = (stamp, None)
                profiles.refresh(held, facts, samples, objective, _markers())
        return profiles.current(held)
    except Exception:  # noqa: BLE001 -- the notebook works without its profile
        log.warning("the profile of %s was not read", notebook_id, exc_info=True)
        return None


def told_then(notebook_id):
    """`f(text, at)`: why an answer given at `at` no longer holds, or None: it names what the study was taken to be then
    (by that name or another of the same tissue, "CRC"), and somebody has said since that it is something else."""
    from plexora.intelligence.profile import _graph
    from plexora.intelligence.profile import store as profiles

    held = _store(notebook_id)
    try:
        was, now = (profiles.earlier(held), profiles.current(held) or {}) if held is not None else ([], {})
    except Exception:  # noqa: BLE001 -- the answers show without it
        log.warning("what the study was before was not read", exc_info=True)
        was = []
    graph = _markers() if was else None

    def listed(value):
        return [str(v) for v in (value if isinstance(value, (list, tuple)) else [value]) if v]

    def why(text, at):
        for w in was:
            value = (now.get(w["field"]) or {}).get("value")
            gone = [v for v in listed(w["value"]) if v.casefold() not in {x.casefold() for x in listed(value)}]
            if (at or 0) >= w["until"] or not gone:
                continue
            said = {c for c, _ in _graph.contexts_in(graph, text)}
            for v in gone:
                if re.search(rf"(?<!\w){re.escape(v)}(?!\w)", text, re.I) or _graph.context_of(graph, v) in said:
                    return f"The study's {w['field']} was {v} then. " + (
                        f"It is {' and '.join(listed(value))} now." if value else "That was taken back.")
        return None
    return why


def gaps(notebook_id, profile=None) -> list:
    """What is not known about this study: `[{kind, what, then, about}]` (`profile.coverage`)."""
    from plexora.intelligence.profile import coverage
    from plexora.intelligence.record import study as studies

    profile = profile if profile is not None else of(notebook_id)
    held = _store(notebook_id)
    if not profile or held is None:
        return []
    try:
        return coverage.gaps(profile, _markers(), (studies.objective(held) or {}).get("text") or "")
    except Exception:  # noqa: BLE001
        log.warning("the gaps of %s were not read", notebook_id, exc_info=True)
        return []


def lines(notebook_id) -> list:
    """The profile in three lines, then what is not known here (at most three)."""
    from plexora.intelligence.profile import infer

    profile = of(notebook_id)
    if not profile:
        return []
    unknown = [g["what"] for g in gaps(notebook_id, profile)[:MOST_GAPS]]
    return infer.lines(profile) + (["Not known here: " + " ".join(unknown)] if unknown else [])


def view(notebook_id) -> dict:
    """For the page: each field with where it came from, the lines and the gaps."""
    profile = of(notebook_id)
    return {"profile": profile, "lines": lines(notebook_id) if profile else [], "gaps": gaps(notebook_id, profile)}


#: The card's lines, in order, with the word each is shown under.
NAMES = (("modality", "Measured"), ("tissue", "Tissue"), ("disease", "Disease"), ("species", "Species"),
         ("design", "Design"), ("panel", "Panel"))
#: Under what a lookup found.
SOURCE_NOTE = "A source is background, never evidence for a result."
#: Markers named on the panel line before "and N more".
MOST_NAMED = 10


def _sentence(text) -> str:
    text = " ".join(str(text or "").split())
    return text[:1].upper() + text[1:] if text else ""


def _names(value) -> list:
    if value is None:
        return []
    return [str(v) for v in ([value] if isinstance(value, str) else value) if str(v).strip()]


def _design_text(value) -> str:
    from plexora.intelligence.profile import infer

    samples, units, unit = int(value.get("samples") or 0), int(value.get("units") or 0), value.get("unit")
    named = bool(unit and infer.UNIT.search(str(unit)))
    images = f"{samples} image{'' if samples == 1 else 's'}"
    if named and units and units != samples:
        said = f"{units} patient{'' if units == 1 else 's'}, {images}"
    elif named:
        said = f"{units or samples} patient{'' if (units or samples) == 1 else 's'}, 1 image each"
    else:
        said = f"{images}, no column names the patient"
    for column, levels in list((value.get("patients_per_group") or {}).items())[:1]:
        said += f"; {column}: " + " against ".join(str(level) for level in levels)
    return said


def _line(profile, name, label) -> dict:
    """One line of the card: what it says, where it came from, and how a person corrects it."""
    from plexora.intelligence.profile import infer

    held = (profile or {}).get(name) or {}
    value, by, why = held.get("value"), held.get("from"), _sentence(held.get("why"))
    edit = {"kind": "names", "value": ", ".join(_names(value)), "hint": "Separate several with commas"}
    if name == "modality":
        panel = ((profile or {}).get("panel") or {}).get("value") or {}
        n = int(panel.get("n") or 0)
        unit = "gene" if value in ("spatialTranscriptomics", "scRNASeq") else "marker"
        text = _sentence(infer.MODALITY_WORDS.get(value, value or "")) + (f", {n:,} {unit}{'' if n == 1 else 's'}"
                                                                         if value and n else "")
        edit = {"kind": "choice", "value": value or "",
                "options": [[m, _sentence(infer.MODALITY_WORDS[m])] for m in infer.MODALITIES]}
    elif name == "design":
        value = value or {}
        text = _design_text(value) if value.get("samples") else ""
        edit = {"kind": "part", "part": "unit", "value": str(value.get("unit") or ""),
                "hint": "The column that names the patients"}
    elif name == "panel":
        markers = _names((value or {}).get("markers"))
        more = len(markers) - MOST_NAMED
        text = ", ".join(markers[:MOST_NAMED]) + (f" and {more:,} more" if more > 0 else "")
        edit = {"kind": "part", "part": "markers", "value": ", ".join(markers), "hint": "Separate markers with commas"}
    else:
        names = _names(value)
        text = ", ".join(_sentence(infer.american(v)) for v in names)
        if not names and by == "person":
            text = f"No {name}"
    if by == "person":
        came = "You said"
    elif not text:
        came = why + "." if why else ""
    elif by == "data":
        came = "From the data"
    else:
        came = "A guess: " + (why[:1].lower() + why[1:] if why else "not confirmed")
    return {"field": name, "name": label, "text": text or "Not known", "known": bool(text), "from": came,
            "at": held.get("at") if by == "person" else None, "said": by == "person", "edit": edit}


def about(notebook_id) -> dict | None:
    """The card "What this study is": its lines (the six fields, and which columns are batches), and the first thing not known here. None with no record."""
    profile = of(notebook_id)
    if not profile:
        return None
    found = gaps(notebook_id, profile)
    gap = None
    if found:
        what = " ".join(str(found[0]["what"]).split())
        head, _, rest = what.partition(". ")
        gap = {"index": 0, "text": head.rstrip(".") if rest else what.rstrip("."),
               "detail": rest.strip(), "lookup": found[0].get("then") == "lookup"}
    lines = []
    for name, label in NAMES:
        lines.append(_line(profile, name, label))
        if name == "design":
            lines.append(_batches(notebook_id, profile))
    return {"lines": lines, "gap": gap}


def _batches(notebook_id, profile) -> dict:
    """The card's line for which sample columns are batches: what a person listed (none is an answer), else not said.
    A column that splits the samples as the compared groups do holds a result at "Too little data" when it is listed
    here, at "Weak" while nobody said, and not at all once a list was given without it."""
    from plexora.plugins.scimap.server import designcheck

    said = designcheck.declared(notebook_id).get("batches")
    held = (profile or {}).get("design") or {}
    read = (held.get("value") or {}).get("batches") or []
    text = ", ".join(str(c) for c in said) if said else "None" if said is not None else ""
    # Nobody said: the columns that read as batches are named as a guess, so "Not said" is not read as "there are none".
    guess = "Not said. A guess: " + ", ".join(str(c) for c in read) if read else "Not said"
    return {"field": "design", "key": "batches", "name": "Batches", "text": text or guess, "known": bool(text),
            "from": "You said" if said is not None else "Columns made by how the samples were processed, not by what they are",
            "at": held.get("at") if said is not None else None, "said": said is not None,
            "edit": {"kind": "part", "part": "batches", "value": ", ".join(str(c) for c in (said if said is not None else read)),
                     "hint": "Columns that are batches, or empty for none"}}


def _sample_columns(notebook_id) -> dict:
    """`{name as typed, folded: the column}` of the sample details."""
    from plexora.plugins.scimap.server import designcheck, store, tools

    return {str(c).casefold(): c for c in designcheck._columns(tools._sample_rows(store.load(notebook_id)))}  # noqa: SLF001


def look_up(notebook_id, index=0) -> dict:
    """What the free sources say on one thing not known here: a marker's entry, or papers. No model, no credits."""
    from plexora.plugins.scimap.server import lookups
    from plexora.plugins.scimap.server.adapter import RunError

    found = gaps(notebook_id)
    try:
        gap = found[int(index)]
    except (IndexError, TypeError, ValueError):
        raise RunError("invalid_input", "That is known now.") from None
    about_ = [str(a) for a in gap.get("about") or ()][:3]
    if gap.get("then") != "lookup" or not about_:
        raise RunError("invalid_input", "Nothing here can be looked up for that.")
    rows = []
    if gap["kind"] == "marker":
        for name in about_:
            said = lookups.marker(notebook_id, name)
            protein = said.get("protein")
            text = said.get("marks") or said.get("text") or (protein.get("text") if isinstance(protein, dict) else protein)
            source = said.get("source") or (protein.get("source") if isinstance(protein, dict) else None) or {}
            rows.append({"title": said.get("marker") or name, "detail": _sentence(text)[:300] if text else
                         "Nothing found.", "url": source.get("url")})
        return {"found": rows, "note": SOURCE_NOTE}
    said = lookups.search(notebook_id, " ".join(about_) + " markers", where="papers", limit=3)
    rows = [{"title": s.get("title"), "detail": " · ".join(str(x) for x in (s.get("venue"), s.get("year")) if x),
             "url": s.get("url")} for s in said.get("sources") or ()]
    return {"found": rows, "note": SOURCE_NOTE if rows else "Nothing was found."}


def correct(notebook_id, name, value, *, why="") -> dict:
    """A person's word for one field (`value` None: there is none; `clear=True` through `clear`)."""
    from plexora.intelligence.profile import store as profiles

    held = _store(notebook_id)
    if held is None:
        raise ValueError("This notebook has no study record yet.")
    if name == "design" and isinstance(value, dict) and "batches" in value:
        listed = value["batches"]
        listed = [listed] if isinstance(listed, str) else list(listed or ())
        known = _sample_columns(notebook_id)
        missing = [str(c) for c in listed if str(c).strip().casefold() not in known]
        if missing:
            raise ValueError(f"No sample column is called {missing[0]}.")
        value = {**value, "batches": list(dict.fromkeys(known[str(c).strip().casefold()] for c in listed))}
    if name == "design" and isinstance(value, dict) and str(value.get("unit") or "").strip():
        # A patient column the samples do not have counted nothing, and the card still read "You said".
        known = _sample_columns(notebook_id)
        if str(value["unit"]).strip().casefold() not in known:
            raise ValueError(f"No sample column is called {value['unit']}.")
        value = {**value, "unit": known[str(value["unit"]).strip().casefold()]}
    profiles.set_field(held, name, value, by="person", why=why)
    return view(notebook_id)


def clear(notebook_id, name) -> dict:
    from plexora.intelligence.profile import store as profiles

    held = _store(notebook_id)
    if held is None:
        raise ValueError("This notebook has no study record yet.")
    profiles.clear_field(held, name, by="person")
    return view(notebook_id)


_skills = None


def for_tool(notebook_id, tool_id) -> dict:
    """What this study adds to a tool's own description, found by code from the profile: the part of SCIMAP Pro's
    guide about this analysis, the marker facts that differ in this tissue, and what this kind of data cannot
    show. `{}` when there is nothing, or no record yet. Bounded: about 3,000 characters at most."""
    global _skills
    if not notebook_id:
        return {}
    try:
        from plexora.intelligence.profile import retrieve

        from plexora.plugins.scimap.server import registry

        found = of(notebook_id)
        if not found:
            return {}
        functions = [f.get("key") or f.get("name") for f in registry.functions(tool_id)]
        functions = [f for f in functions if f]
        if not functions:
            return {}
        if _skills is None:
            _skills = retrieve.load_skills()
        got = retrieve.for_move(found, {"function": functions[0], "functions": functions, "kind": "run"},
                                skills=_skills, markers=_markers(), skill_chars=1200, marker_chars=1000,
                                limit_chars=600, lessons=_lessons_for(notebook_id, functions))
        return {k: got[k] for k in ("limits", "markers", "skill", "lessons") if got.get(k)}
    except Exception:  # noqa: BLE001 -- the tool is described without it
        log.warning("nothing was retrieved for %s", tool_id, exc_info=True)
        return {}


def _lessons_for(notebook_id, functions) -> list:
    """The lessons that bear on a tool: this study's about its functions, then the ones that hold across studies."""
    from plexora.intelligence.record import study as studies

    from plexora.plugins.scimap.server import learning

    held = _store(notebook_id)
    own = []
    if held is not None:
        for function in functions[:3]:
            own += [n for n in studies.lessonsFor(held, function=function, limit=5) if n not in own]
    return [*own, *learning.shared_for(notebook_id)]


def lesson_lines(notebook_id) -> list:
    """The lessons this study's model reads with every turn (`context.cards.lessons`); none with no record."""
    from plexora.intelligence.context import cards

    held = _store(notebook_id)
    if held is None:
        return []
    from plexora.plugins.scimap.server import learning

    return cards.lessons(held, profile=of(notebook_id), shared=learning.shared_for(notebook_id))


def card(notebook_id, question_id=None, budget=6000) -> str:
    """The study as a model reads it, from the record alone (`context.cards`); empty with no record."""
    from plexora.intelligence.context import cards

    held = _store(notebook_id)
    if held is None:
        return ""
    try:
        from plexora.plugins.scimap.server import learning

        return cards.card(held, question_id=question_id, profile=of(notebook_id), budget=budget,
                          shared=learning.shared_for(notebook_id))
    except Exception:  # noqa: BLE001
        log.warning("the card of %s was not made", notebook_id, exc_info=True)
        return ""
