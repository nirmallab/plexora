"""What a study keeps above its questions: the objective, decisions, lessons and resources.

A study is one record (`store.InquiryStore`) for one line of research, over
any number of datasets and notebooks. Beside its questions and claims it keeps

    objective   what the research is for; one is current, and a new one
                supersedes it with its reason
    decision    a choice and why it was made: who made it, what it is about,
                what was turned down
    lesson      an approach that did not work, or a correction a person made,
                why, and where that applies (`scope`), so nobody tries it
                again without a new reason
    resource    something the work can use: a dataset, a tool, an amount of
                credits, with where it came from and its terms

None of these is evidence and none is ever a premise (`graph.STUDY_TYPES`):
an objective makes a question worth asking, never an answer more likely. A
model may propose any of them; only a person sets the objective, and each
says who wrote it.
"""

from __future__ import annotations

import re

from ._text import digest, overlap, tokens
from .actions import ActionError, _edge, _text
from .store import actorOf, newId

DECISION_STATES = ("made", "open", "reversed")
RESOURCE_KINDS = ("dataset", "tool", "credits", "document", "other")
#: How a lesson came about: a run that failed, a result nothing could be read from, a wrong turn.
LESSON_KINDS = ("failed", "uninformative", "misleading", "not_measurable", "corrected")
#: How far a lesson reaches: this study, data of this kind, or everywhere. Beyond its study only through
#: `plexora.intelligence.lessons` (two studies, or a person's word).
SCOPES = ("study", "data_kind", "everywhere")
#: Shared words at which two lessons say the same thing.
SAME_LESSON = 0.7


def objective(reader) -> dict | None:
    """The objective in force: the latest that nothing supersedes."""
    held = [n for n in reader.nodes("objective") if (n.get("state") or "current") == "current"]
    return held[-1] if held else None


def setObjective(store, text: str, *, by="user", why: str = "", success: str = "") -> dict:
    """The study's objective, a person's to set. An earlier one is kept and superseded, with `why`."""
    text = _text(text, "objective")
    actor = actorOf(by)
    if actor["kind"] != "person":
        raise ActionError("needs_person", "the objective is the scientist's to set")

    def work(tx):
        before = objective(tx)
        if before is not None and before["text"] == text and (before["props"] or {}).get("success") == (success or None):
            return {"id": before["id"], "changed": False}
        oid = newId("ob")
        tx.emit("objective.created", {"id": oid, "type": "objective", "title": text[:200], "text": text,
                                      "state": "current", "by": actor,
                                      "props": {"why": why[:500] or None, "success": success[:500] or None}})
        if before is not None:
            tx.emit("node.updated", {"id": before["id"], "fields": {"state": "superseded"}})
            _edge(tx, oid, before["id"], "supersedes")
            for edge in tx.edgesFrom(before["id"], "pursues"):
                _edge(tx, oid, edge["dst"], "pursues")
        return {"id": oid, "changed": True, "supersedes": (before or {}).get("id")}

    result, revision = store.transact(f"objective:{newId('k')}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def pursue(tx, question_id: str) -> None:
    """A question asked in a study serves its objective, when it has one."""
    held = objective(tx)
    if held is not None and tx.edge(held["id"], question_id, "pursues") is None:
        _edge(tx, held["id"], question_id, "pursues")


def decide(store, text: str, *, why: str = "", about=(), instead=(), by="user", state: str = "made") -> dict:
    """One decision with its reason, about any nodes; `instead`: what was turned down."""
    text = _text(text, "decision")
    if state not in DECISION_STATES:
        raise ActionError("invalid_input", f"a decision is one of {list(DECISION_STATES)}, not {state!r}")
    if state == "made" and not str(why or "").strip():
        raise ActionError("invalid_input", "say why: a decision without its reason cannot be judged later")
    actor = actorOf(by)

    def work(tx):
        did = newId("de")
        tx.emit("decision.created", {"id": did, "type": "decision", "title": text[:200], "text": text, "state": state,
                                     "by": actor, "props": {"why": " ".join(str(why or "").split())[:1000] or None,
                                                            "instead": [str(i)[:300] for i in instead][:6]}})
        for node_id in dict.fromkeys(about or ()):
            _edge(tx, did, node_id, "about")
        return {"id": did}

    result, revision = store.transact(f"decision:{newId('k')}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def reverse(store, decision_id: str, *, why: str, by="user") -> dict:
    """A decision taken back, with the reason; it stays in the record."""
    why = _text(why, "reason")
    actor = actorOf(by)

    def work(tx):
        node = tx.node(decision_id)
        if node is None or node["node_type"] != "decision":
            raise ActionError("not_found", f"no decision {decision_id!r}")
        tx.emit("node.updated", {"id": node["id"], "fields": {"state": "reversed", "props": {
            "reversed_why": why, "reversed_by": actor}}})
        return {"id": node["id"], "state": "reversed"}

    result, revision = store.transact(f"reverse:{decision_id}:{store.revision()}", work, actor=actor)
    return {**(result or {}), "revision": revision}


_QUOTED = re.compile("\u201c([^\u201d]*)\u201d")


def sameLesson(a: str, b: str) -> bool:
    """Whether two lessons say the same: most of their words in common, and what each quotes (the hypothesis, the
    doubt) the same, so "rejected \u201cB cells ...\u201d" and "rejected \u201cNK cells ...\u201d" are two lessons."""
    qa, qb = _QUOTED.findall(a), _QUOTED.findall(b)
    if (qa or qb) and (len(qa) != len(qb) or any(overlap(tokens(x), tokens(y)) < SAME_LESSON
                                                  for x, y in zip(qa, qb))):
        return False
    return overlap(tokens(a), tokens(b)) >= SAME_LESSON


def learn(store, text: str, *, kind: str = "failed", applies: str = "", function: str | None = None,
          dataset: str | None = None, about=(), refs=(), by="system", scope: str = "study",
          signal: str | None = None, key: str | None = None, more: dict | None = None) -> dict:
    """A lesson, kept once: one that says the same about the same function and
    dataset is counted (`times`), not repeated. `signal`: what raised it (a
    person rejecting a claim, say); `key`: written once however often it is
    called with the same key (the event it was read from). `more`: fields to
    keep with it."""
    text = _text(text, "lesson")
    if kind not in LESSON_KINDS:
        raise ActionError("invalid_input", f"a lesson is one of {list(LESSON_KINDS)}, not {kind!r}")
    if scope not in SCOPES:
        raise ActionError("invalid_input", f"a lesson's scope is one of {list(SCOPES)}, not {scope!r}")
    actor = actorOf(by)

    def work(tx):
        for held in tx.nodes("lesson"):
            props = held.get("props") or {}
            if (props.get("function"), props.get("dataset")) == (function, dataset) and sameLesson(text, held["text"]):
                tx.emit("node.updated", {"id": held["id"], "fields": {"props": {
                    "times": int(props.get("times") or 1) + 1,
                    "refs": list(dict.fromkeys([*(props.get("refs") or ()), *refs]))[:20]}}})
                return {"id": held["id"], "new": False}
        lid = newId("le")
        tx.emit("lesson.created", {"id": lid, "type": "lesson", "title": text[:200], "text": text, "kind": kind,
                                   "state": "kept", "by": actor, "props": {
                                       "applies": " ".join(str(applies or "").split())[:500] or None,
                                       "function": function, "dataset": dataset, "times": 1,
                                       "scope": scope, "signal": signal, "refs": list(refs)[:20], **(more or {})}})
        for node_id in dict.fromkeys(about or ()):
            _edge(tx, lid, node_id, "learned_from")
        return {"id": lid, "new": True}

    result, revision = store.transact(f"lesson:{key or newId('k')}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def lessonsFor(reader, *, function: str | None = None, dataset: str | None = None, text: str = "", limit: int = 5) -> list:
    """The lessons that bear on what is about to be done: about this function,
    on this dataset or any, closest in words first."""
    said = tokens(text)
    out = []
    for node in reader.nodes("lesson"):
        props = node.get("props") or {}
        if node.get("state") != "kept" or props.get("dataset") not in (None, dataset):
            continue
        same = function is not None and props.get("function") == function
        near = overlap(said, tokens(node["text"])) if said else 0.0
        if same or near >= 0.25 or (function is None and not said):
            out.append((not same, -near, -int(props.get("times") or 1), node["id"], node))
    return [o[-1] for o in sorted(out, key=lambda o: o[:4])][:limit]


def addResource(store, name: str, *, kind: str = "dataset", source: str = "", license: str = "",  # noqa: A002
                citation: str = "", public: bool = False, where: str = "", props: dict | None = None, by="user") -> dict:
    """Something the study can use; the same source is one resource, brought up to date."""
    name = _text(name, "name")
    if kind not in RESOURCE_KINDS:
        raise ActionError("invalid_input", f"a resource is one of {list(RESOURCE_KINDS)}, not {kind!r}")
    actor = actorOf(by)
    rid = f"rs_{digest({'k': kind, 's': source or name}, 5)}"
    fields = {"source": source or None, "license": license or None, "citation": citation or None,
              "public": bool(public), "where": where or None, **(props or {})}

    def work(tx):
        held = tx.node(rid)
        if held is None:
            tx.emit("resource.created", {"id": rid, "type": "resource", "title": name[:200], "text": name, "kind": kind,
                                         "state": "available", "props": fields, "by": actor})
        elif held["text"] != name or any((held["props"] or {}).get(k) != v for k, v in fields.items()):
            tx.emit("node.updated", {"id": rid, "fields": {"text": name, "title": name[:200], "props": fields}})
        return {"id": rid}

    result, revision = store.transact(f"resource:{newId('k')}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def card(reader) -> dict:
    """The study in one small view, for a page's head or a model's first look."""
    held = objective(reader)
    row = lambda n, *keys: {"id": n["id"], "text": n["text"], "state": n.get("state"), "by": n.get("by"),  # noqa: E731
                            **{k: (n.get("props") or {}).get(k) for k in keys}}
    return {"objective": row(held, "why", "success") if held else None,
            "decisions": [row(n, "why", "instead") for n in reader.nodes("decision")][-8:],
            "lessons": [{**row(n, "applies", "function", "dataset", "times", "scope"), "kind": n.get("kind")}
                        for n in reader.nodes("lesson")][-8:],
            "resources": [{**row(n, "source", "license", "public"), "kind": n.get("kind")}
                          for n in reader.nodes("resource")][:20],
            "revision": reader.revision()}
