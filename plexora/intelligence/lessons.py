"""Lessons: what the work learns from being corrected, kept in its study and, when it holds in two, beyond it.

    harvest(store, profile=...)           read the record's new signals and keep a lesson for each (by code)
    removed_step(store, step, ...)        a person removed a step the assistant had added
    applies_for(profile)                  where a lesson read on this study applies, in words `retrieve` matches
    Pool()                                the lessons across studies, beside the person's notes
        observe(study, lesson)            a study kept this lesson
        promote(id, scope=...)            a person says it holds beyond its study
        forget(id)                        a person takes it away
        shared(limit=...)                 the ones that hold beyond a study, most seen first
        listing()                         all of them, for the person

The signals, each read from the record's log with who did it (`harvest`):

    claim_rejected       a person rejected a hypothesis                 corrected    this study
    doubt_settled        a person settled a doubt (dealt with, or not)  corrected    this study
    profile_corrected    a person corrected what the study is           corrected    this study
    critic_overturned    a claim did not hold in the run its objection  misleading   data of this kind
                         named
    step_removed         a person removed a step the assistant added    corrected    this study
                         (the notebook says so: `removed_step`)

A lesson is advice about how to work, never evidence: nothing here writes a claim, a link or a status, and the
assessment never reads a lesson. What a person said about their own samples is a fact about those samples and stays with
its study. Any other lesson moves beyond its study only after two different studies kept it, or when a person
says so (`Pool.promote`); until then other studies never see it. At most three that match the study's profile go into
a card (`context.cards`), never into the system text.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from .record import study as studies
from .record._text import digest
from .record.store import actorOf

SIGNALS = {
    "claim_rejected": ("corrected", "study"),
    "doubt_settled": ("corrected", "study"),
    "profile_corrected": ("corrected", "study"),
    "critic_overturned": ("misleading", "data_kind"),
    "step_removed": ("corrected", "study"),
}
#: What a person said about their own samples: true of no other study's, however many say something like it.
ABOUT_SAMPLES = frozenset({"doubt_settled", "profile_corrected"})
#: The preference that says how far the log was read.
READ_TO = "lessons:read_to"
#: How a person can settle a doubt without it holding.
DID_NOT_APPLY = frozenset({"not_applicable", "does_not_apply", "dismissed", "irrelevant", "rejected"})
#: An objection's answer when the claim did not hold in the run it named (`critic.rivals._answer`).
DID_NOT_HOLD = "the claim did not hold in it"
#: What a lesson may be `learned_from` (`record.graph`).
LEARNED_FROM = ("question", "claim", "objective", "opportunity")
#: Studies that must keep a lesson before others see it.
STUDIES_TO_SHARE = 2
MOST_POOLED = 500
_KIND_WORDS = {"imaging": "multiplexed imaging", "cell": "spatial transcript counts per cell",
               "spot": "spatial transcript counts per spot", "bin": "spatial transcript counts per bin",
               "scRNASeq": "single-cell transcript counts"}


def _value(profile, name):
    return ((profile or {}).get(name) or {}).get("value")


def _words(value) -> list:
    return [] if not value else [value] if isinstance(value, str) else [str(v) for v in value]


def applies_for(profile) -> str:
    """`multiplexed imaging; colon; colorectal cancer`: what `retrieve.matching` reads a lesson's reach from."""
    parts = [_KIND_WORDS.get(str(_value(profile, "modality") or ""), "")]
    for name in ("tissue", "disease"):
        parts += _words(_value(profile, name))
    return "; ".join(p for p in parts if p)


def _quote(text, most=160) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0] + "\u2026"


def _test_function(reader, claim_id):
    from .record import hypotheses

    found = hypotheses.current(reader, claim_id) or {}
    return (found.get("test") or {}).get("function")


def _actors(reader, since) -> dict:
    return {int(r["revision"]): (r.get("actor") or {}) for r in reader.revisions(since)}


def _said(value) -> str:
    if isinstance(value, dict):
        return ", ".join(f"{k} {v}" for k, v in value.items() if v not in (None, "", [], {})) or "nothing"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value) or "nothing"
    return "none" if value is None else str(value)


def _signals(reader, since, profile) -> list:
    """`(key, signal, text, function, about)` for each signal in the log after revision `since`."""
    actors = _actors(reader, since)
    applies = applies_for(profile)
    out = []
    for event in reader.events(since, types=("node.updated",)):
        payload, revision = event.get("payload") or {}, int(event["revision"])
        fields = payload.get("fields") or {}
        node = reader.node(payload.get("id") or "")
        if node is None:
            continue
        person = (actors.get(revision) or {}).get("kind") == "person"
        kind = node.get("node_type")
        if kind == "claim" and person and fields.get("state") == "rejected":
            function = _test_function(reader, node["id"])
            text = f"A person rejected the hypothesis \u201c{_quote(node['text'])}\u201d" + (
                f", tested with {function}" if function else "") + ": do not argue for it again without new evidence."
            out.append((event["event_id"], "claim_rejected", text, function, [node["id"]], ""))
        elif kind == "assumption" and person and fields.get("state") not in (None, "open"):
            how = str(fields["state"])
            claims = [reader.claim(e["src"]) for e in reader.edgesTo(node["id"], "confounded_by")]
            on = next((c for c in claims if c), None)
            said = "it did not apply here" if how in DID_NOT_APPLY else "it had to be dealt with"
            text = (f"The doubt \u201c{_quote(node['text'])}\u201d" + (f" about \u201c{_quote(on['text'], 100)}\u201d"
                                                                     if on else "") + f" was settled by a person: {said}.")
            out.append((event["event_id"], "doubt_settled", text, _test_function(reader, on["id"]) if on else None,
                        [node["id"], *([on["id"]] if on else [])], applies))
        elif kind == "assumption" and node.get("kind") == "objection":
            answer = (fields.get("props") or {}).get("answer") or {}
            if answer.get("says") != DID_NOT_HOLD:
                continue
            props = node.get("props") or {}
            claim = reader.claim(props.get("claim") or "")
            tool = (props.get("rule_out") or {}).get("tool") or (props.get("rule_out") or {}).get("function")
            text = ((f"\u201c{_quote(claim['text'], 100)}\u201d" if claim else "A claim") +
                    f" did not hold when checked for \u201c{_quote(node['text'], 120)}\u201d" +
                    (f" with {tool}" if tool else "") + ": check that before calling such a claim supported.")
            out.append((event["event_id"], "critic_overturned", text,
                        _test_function(reader, claim["id"]) if claim else None,
                        [node["id"], *([claim["id"]] if claim else [])], applies))
        elif kind == "profile" and person:
            props = fields.get("props") or {}
            read, said = props.get("read") or {}, props.get("said") or {}
            for name, given in sorted(said.items()):
                value = (given or {}).get("value")
                before = (read.get(name) or {}).get("value")
                if value == before:
                    continue
                field_name = name.replace('_', ' ')
                text = (f"What the study is: its {field_name} was read as {_quote(_said(before), 80)}, "
                        f"and a person said {_quote(_said(value), 80)}." if before not in (None, "", [], {}) else
                        f"What the study is: its {field_name} is {_quote(_said(value), 80)}, as a person said.")
                out.append((f"profile:{name}:{event['event_id']}", "profile_corrected", text, None, [node["id"]],
                            applies))
    return out


def _replaced(store, name, text, key) -> bool:
    """A person corrected the same field again: what the earlier lesson said of it no longer holds, and is retired.
    False when the lesson kept now says this very thing."""
    old = [n["id"] for n in store.nodes("lesson") if (n.get("props") or {}).get("signal") == "profile_corrected"
           and ((n.get("props") or {}).get("field") == name or
                n["text"].startswith(f"What the study is: its {name.replace('_', ' ')} "))]
    if any(store.node(i)["text"] == text for i in old):
        return False
    if old:
        def work(tx):
            for i in old:
                tx.emit("node.updated", {"id": i, "fields": {"state": "replaced", "retired": True}})
        store.transact(f"lesson:replaced:{key}:{store.revision()}", work, actor=actorOf("system"))
    return True


def harvest(store, *, profile=None, study_id=None, pool=None) -> list:
    """Keep a lesson for each signal written since the last harvest; the lessons kept now (`{id, new, signal}`). With
    a `pool` and `study_id`, each is also observed there. Free: no model, no credits."""
    since = int(store.preference(READ_TO) or 0)
    upto = store.revision()
    if upto <= since:
        return []
    kept = []
    for key, signal, text, function, about, applies in _signals(store, since, profile):
        kind, scope = SIGNALS[signal]
        # What a lesson is `learned_from` is a claim or a question; a doubt or the profile it rests on is a ref.
        nodes = [(i, (store.node(i) or {}).get("node_type")) for i in about]
        if signal == "profile_corrected" and not _replaced(store, key.split(":")[1], text, key):
            continue  # said already: each change of the study lists every correction made so far
        made = studies.learn(store, text, kind=kind, scope=scope, signal=signal, function=function,
                             about=[i for i, t in nodes if t in LEARNED_FROM],
                             refs=[f"{t}:{i}" for i, t in nodes if t not in LEARNED_FROM],
                             applies=applies, key=f"{signal}:{key}", by="system",
                             more={"field": key.split(":")[1]} if signal == "profile_corrected" else None)
        if made.get("id"):
            kept.append({"id": made["id"], "new": made.get("new", False), "signal": signal})
    # Read to this very revision: the lessons just kept, and this mark, are not signals to read again.
    store.transact(f"{READ_TO}:{upto}", lambda tx: tx.emit("preference.set", {
        "key": READ_TO, "value": tx.number, "by": actorOf("system")}), actor=actorOf("system"))
    if pool is not None and study_id:
        for item in kept:
            node = store.node(item["id"])
            if node is not None:
                pool.observe(study_id, node)
    return kept


def removed_step(store, step: dict, *, profile=None, by="person") -> dict:
    """A person removed a step the assistant had added: `step` is `{cell, tool, name, function}`."""
    name = step.get("name") or step.get("tool") or "a"
    text = f"A person removed a {name} step the assistant had added: ask before adding one like it here."
    kind, scope = SIGNALS["step_removed"]
    return studies.learn(store, text, kind=kind, scope=scope, signal="step_removed", function=step.get("function"),
                         applies=applies_for(profile), refs=[f"cell:{step['cell']}"] if step.get("cell") else (),
                         key=f"step_removed:{step.get('cell') or digest(step, 6)}", by=actorOf(by))


# -- across studies --------------------------------------------------------------------------------------------


class Pool:
    """The lessons every study kept, in one JSON file under the engine's folder (`paths.home()/lessons.json`).

    An entry is `{id, text, kind, scope, function, applies, signal, studies: [...], times, promoted, by, at}`. The
    same lesson from two studies (same function, the same words for the most part) is one entry with both studies.
    """

    def __init__(self, path=None):
        if path is None:
            from . import paths

            path = paths.home() / "lessons.json"
        self.path = Path(path)
        self._lock = threading.Lock()

    def _read(self) -> list:
        try:
            held = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [e for e in held.get("lessons") or [] if isinstance(e, dict)] if isinstance(held, dict) else []

    def _write(self, entries) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".json.part")
        part.write_text(json.dumps({"lessons": entries[-MOST_POOLED:]}, indent=1), encoding="utf-8")
        part.replace(self.path)

    def observe(self, study_id, lesson: dict) -> dict:
        """A study kept `lesson` (a record node): counted once per study."""
        props = lesson.get("props") or {}
        text, function = lesson.get("text") or "", props.get("function")
        with self._lock:
            entries = self._read()
            for entry in entries:
                if entry.get("function") == function and entry.get("signal") == props.get("signal") and \
                        studies.sameLesson(text, entry["text"]):
                    if study_id not in entry["studies"]:
                        entry["studies"].append(study_id)
                    entry["times"] = int(entry.get("times") or 1) + (0 if lesson["id"] in entry.get("seen", ())
                                                                     else 1)
                    entry["seen"] = list(dict.fromkeys([*entry.get("seen", ()), lesson["id"]]))[-50:]
                    self._write(entries)
                    return entry
            entry = {"id": f"lx_{digest([text, function], 6)}", "text": text, "kind": lesson.get("kind"),
                     "scope": props.get("scope") or "study", "function": function, "applies": props.get("applies"),
                     "signal": props.get("signal"), "studies": [study_id], "times": 1, "seen": [lesson["id"]],
                     "promoted": False, "by": None, "at": time.time()}
            entries.append(entry)
            self._write(entries)
            return entry

    def promote(self, lesson_id, *, scope="data_kind", by="person") -> dict:
        """A person says this lesson holds beyond its study: on data of this kind, or everywhere."""
        if scope not in ("data_kind", "everywhere"):
            raise ValueError("a lesson is promoted to data_kind or everywhere")
        actor = actorOf(by)
        if actor["kind"] != "person":
            raise PermissionError("only a person promotes a lesson")
        with self._lock:
            entries = self._read()
            for entry in entries:
                if entry["id"] == lesson_id:
                    entry.update(promoted=True, scope=scope, by=actor, promoted_at=time.time())
                    if scope == "everywhere":
                        entry["applies"] = None
                    self._write(entries)
                    return entry
        raise KeyError(lesson_id)

    def forget(self, lesson_id) -> bool:
        with self._lock:
            entries = self._read()
            kept = [e for e in entries if e["id"] != lesson_id]
            if len(kept) == len(entries):
                return False
            self._write(kept)
            return True

    @staticmethod
    def holds(entry) -> bool:
        """Whether it reaches beyond its study: a person said so, or two studies kept it (not one it was only
        ever meant for)."""
        if entry.get("promoted"):
            return True
        if entry.get("signal") in ABOUT_SAMPLES:
            return False
        return len(set(entry.get("studies") or ())) >= STUDIES_TO_SHARE

    def shared(self, *, besides=None, limit: int = 50) -> list:
        """The lessons that hold beyond a study, most seen first, as record-like nodes (`{id, text, props}`) so a card
        and `retrieve.matching` read them as they read a study's own. `besides`: leave out the ones only this study
        kept (it reads its own)."""
        rows = [e for e in self._read() if self.holds(e)]
        if besides:
            rows = [e for e in rows if set(e.get("studies") or ()) - {besides} or e.get("promoted")]
        rows.sort(key=lambda e: (-len(set(e.get("studies") or ())), -int(e.get("times") or 1), e["id"]))
        return [{"id": e["id"], "type": "lesson", "kind": e.get("kind"), "text": e["text"], "state": "kept",
                 "props": {"applies": e.get("applies"), "function": e.get("function"), "times": e.get("times"),
                           "scope": e.get("scope"), "studies": len(set(e.get("studies") or ())),
                           "shared": True}} for e in rows[:limit]]

    def listing(self) -> list:
        return [{**{k: v for k, v in e.items() if k != "seen"}, "studies": len(set(e.get("studies") or ())),
                 "holds": self.holds(e)} for e in self._read()]


__all__ = ["Pool", "SIGNALS", "applies_for", "harvest", "removed_step"]
