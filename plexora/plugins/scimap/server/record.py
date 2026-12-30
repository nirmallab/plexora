"""A notebook's questions, kept in its study's record.

`questions.py` works on a **book**: `{questions, hypotheses, critiques}`, plain JSON. This module is where the book
lives. Each part of it is a node of the study's record (`study.store_of`), so what a person asked in a notebook is
the same question the research works on, and there is one record, not two:

    question     a `question` node, serving the study's objective when it has one
    hypothesis   a `claim` of kind `hypothesis`, with what its declared test is about (`_fields`)
    rival        `alternative_to` the question's main hypothesis: neither settles while the other stands
    objection    an open `assumption` under the claim: it holds the claim at weak until addressed

Everything of the book the record has no word for (the declared test, the conversation it came from) travels in the
node's `props.book`. `load` builds the book back; `change` writes the differences as one revision.

The notebook file keeps a copy (`store` meta `questions`), written on each change and **read only once**: when the
notebook has no questions in a record here. That is a notebook opened on another computer, one made before studies,
or one whose study is gone. With a SCIMAP Pro too old to keep a record, the copy is all there is.
"""

from __future__ import annotations

import copy

META_KEY = "questions"
#: Changes of its word kept with a hypothesis.
WORDS_KEPT = 30


def empty() -> dict:
    return {"questions": [], "hypotheses": {}, "critiques": []}


def _copy_of(notebook_id) -> dict:
    from plexora.plugins.scimap.server import store

    return {**empty(), **(store.get_meta(notebook_id, META_KEY, None) or {})}


def _keep_copy(notebook_id, book) -> None:
    from plexora.plugins.scimap.server import store

    store.put_meta(notebook_id, META_KEY, book)


def _held(notebook_id):
    """The record that has this notebook's questions, or None before it has any."""
    from plexora.plugins.scimap.server import study

    study_id = study.of(notebook_id)
    if study_id is None or not study.available():
        return None
    held = study.store_of(study_id)
    return held if held.preference(_key(notebook_id)) is not None else None


def _key(notebook_id) -> str:
    return f"notebook:{notebook_id}"


def load(notebook_id) -> dict:
    held = _held(notebook_id)
    return _copy_of(notebook_id) if held is None else read(held, notebook_id)


def change(notebook_id, fn):
    """`fn(book)` applied to the notebook's book; what it returns. Nothing is written when `fn` raises."""
    from plexora.plugins.scimap.server import store, study

    said = {}
    if not study.available():
        def work(kept):
            book = {**empty(), **copy.deepcopy(kept or {})}
            said["out"] = fn(book)
            return book

        store.update_meta(notebook_id, META_KEY, work, None)
        return said.get("out")
    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    held = study.store_of(study.ensure(notebook_id))
    first = _copy_of(notebook_id) if held.preference(_key(notebook_id)) is None else None

    def revise(tx):
        before = read(tx, notebook_id)
        book = copy.deepcopy(first if first is not None else before)
        said["out"] = fn(book)
        write(tx, notebook_id, before, book)
        said["book"] = book

    held.transact(f"book:{notebook_id}:{held.revision()}:{_nonce()}", revise, actor={"kind": "person", "name": "user"})
    _keep_copy(notebook_id, said["book"])
    return said.get("out")


def put(notebook_id, book) -> None:
    """The whole book, replacing what is there (a notebook that came from elsewhere, or joined another study). Parts
    whose ids the study already uses for another notebook get new ones."""
    from plexora.plugins.scimap.server import study

    if not study.available():
        _keep_copy(notebook_id, book)
        return
    held = study.store_of(study.ensure(notebook_id))
    book = _apart(held, notebook_id, book)

    def replace(now):
        now.clear()
        now.update(copy.deepcopy(book))

    change(notebook_id, replace)


def _nonce() -> str:
    import secrets

    return secrets.token_hex(4)


def _apart(held, notebook_id, book) -> dict:
    import json
    import re

    ids = [q["id"] for q in book["questions"]] + list(book["hypotheses"]) + [c["id"] for c in book["critiques"]]
    taken = {}
    for one in ids:
        node = held.nodeRow(one)
        if node is not None and (node["props"] or {}).get("notebook") != notebook_id:
            taken[one] = f"{one.split('_')[0]}_{_nonce()[:6]}"
    if not taken:
        return book
    text = re.sub(r'"([qho]_[0-9a-f]{6})"', lambda m: f'"{taken.get(m.group(1), m.group(1))}"', json.dumps(book))
    return json.loads(text)


# -- the record as a book -----------------------------------------------------------------------


def _mine(reader, kind, notebook_id) -> list:
    return [n for n in reader.nodes(kind) if (n.get("props") or {}).get("notebook") == notebook_id
            and isinstance((n.get("props") or {}).get("book"), dict)]


def read(reader, notebook_id) -> dict:
    book = empty()
    # In the order they were made: nodes of one revision come sorted by id, the book has its own order.
    by = lambda n: n["props"]["book"].get("order") or 0  # noqa: E731
    made = lambda n: {k: copy.deepcopy(v) for k, v in n["props"]["book"].items() if k != "order"}  # noqa: E731
    for n in sorted(_mine(reader, "claim", notebook_id), key=by):
        book["hypotheses"][n["id"]] = {**made(n), "id": n["id"], "text": n["text"]}
    for n in sorted(_mine(reader, "question", notebook_id), key=by):
        book["questions"].append({**made(n), "id": n["id"], "text": n["text"], "hypotheses": [
            h for h, said in book["hypotheses"].items() if said["question"] == n["id"]]})
    for n in sorted(_mine(reader, "assumption", notebook_id), key=by):
        book["critiques"].append({**made(n), "id": n["id"], "text": n["text"]})
    return book


def write(tx, notebook_id, before, after) -> None:
    """The differences between two books, as events of one revision."""
    from scimappro.ai._inquiry import actions, propagate, study as research

    from plexora.plugins.scimap.server import door

    if tx.preference(_key(notebook_id)) is None:
        tx.emit("preference.set", {"key": _key(notebook_id), "value": {"joined_at": tx.at}, "by": {"kind": "system"}})
    seeds, asked = [], []

    def props(said, order, *drop):
        kept = {k: v for k, v in said.items() if k not in ("id", "text", *drop)}
        return {"notebook": notebook_id, "book": {**kept, "order": order}}

    def make(event, node):
        """A new node, or the one it was before it was removed (a question put back with its id)."""
        if tx.nodeRow(node["id"]) is None:
            tx.emit(event, node)
            return
        fields = {k: node[k] for k in ("title", "text", "state", "props")}
        tx.emit("node.updated", {"id": node["id"], "fields": {**fields, "retired": False},
                                 **({"claim": node["claim"]} if node.get("claim") else {})})

    def retire(node_id):
        for edge in [*tx.edgesFrom(node_id, "alternative_to"), *tx.edgesTo(node_id, "alternative_to")]:
            tx.emit("edge.retired", {"id": edge["id"]})
            seeds.extend((edge["src"], edge["dst"]))
        tx.emit("node.updated", {"id": node_id, "fields": {"retired": True}})

    was = {q["id"]: (i, q) for i, q in enumerate(before["questions"])}
    now = {q["id"]: (i, q) for i, q in enumerate(after["questions"])}
    for qid, (i, q) in now.items():
        body = props(q, i, "hypotheses")
        if qid not in was:
            make("question.created", {"id": qid, "type": "question", "title": q["text"][:200], "text": q["text"],
                                       "state": _stop(q), "props": body, "by": _actor(q.get("by"))})
            research.pursue(tx, qid)
            asked.append(qid)
        elif was[qid] != (i, q):
            fields = {"props": body, "state": _stop(q)}
            if was[qid][1]["text"] != q["text"]:
                fields.update(text=q["text"], title=q["text"][:200])
            tx.emit("node.updated", {"id": qid, "fields": fields})
            asked.append(qid)
    facts = door.vocabulary(notebook_id)
    old, new = before["hypotheses"], after["hypotheses"]
    for i, (hid, h) in enumerate(new.items()):
        body = props(h, i)
        if hid not in old:
            make("claim.created", {
                "id": hid, "type": "claim", "kind": "hypothesis", "title": h["text"][:200], "text": h["text"],
                "state": None, "by": _actor(h.get("by")), "claim": _fields(h, facts),
                "props": {**body, "role": h["role"], "generated_from": door.seen_before(notebook_id, h["at"])}})
            actions._edge(tx, h["question"], hid, "motivates")  # noqa: SLF001
            seeds.append(hid)
        elif old[hid] != h or list(old).index(hid) != i:
            fields, payload = {"props": body}, {"id": hid}
            if old[hid]["text"] != h["text"]:
                fields.update(text=h["text"], title=h["text"][:200])
            if old[hid].get("test") != h.get("test") or old[hid]["text"] != h["text"]:
                payload["claim"] = _fields(h, facts)
            if h.get("test") and old[hid].get("test") != h["test"]:
                # What was on the page when this test was declared is what suggested it: it cannot also be the test.
                node = tx.node(hid)
                tested = {tx.evidence(link["evidence_id"])["execution_ref"] for link in tx.links(claim=hid)}
                body["generated_from"] = sorted((set((node["props"] or {}).get("generated_from") or ())
                                                 | set(door.seen_before(notebook_id, h["test"]["declared_at"]))) - tested)
            tx.emit("claim.updated", {**payload, "fields": fields})
            seeds.append(hid)
    for hid in old:
        if hid not in new:
            retire(hid)
    for q in after["questions"]:
        main = next((h for h in q["hypotheses"] if new[h]["role"] == "main"), None)
        for hid in q["hypotheses"]:
            edge = (tx.edge(hid, main, "alternative_to") if main and hid != main else None)
            rival = bool(main and hid != main and new[hid]["role"] == "rival")
            if rival and (edge is None or edge["retired_rev"]):
                actions._edge(tx, hid, main, "alternative_to")  # noqa: SLF001
                seeds += [hid, main]
            elif edge is not None and not edge["retired_rev"] and not rival:
                tx.emit("edge.retired", {"id": edge["id"]})
                seeds += [hid, main]
    held = {c["id"]: (i, c) for i, c in enumerate(before["critiques"])}
    kept = {c["id"]: (i, c) for i, c in enumerate(after["critiques"])}
    for cid, (i, c) in kept.items():
        if cid not in held:
            make("assumption.created", {"id": cid, "type": "assumption", "title": c["text"][:200], "text": c["text"],
                                           "kind": "confound", "state": c["state"], "props": props(c, i),
                                           "by": _actor(c.get("by"))})
            actions._edge(tx, c["hypothesis"], cid, "confounded_by")  # noqa: SLF001
            tx.emit("rule.added", {"id": f"ru_{cid}_{tx.number}", "conclusion": c["hypothesis"], "kind": "depends_on_assumption",
                                   "operator": "all", "review": "person",
                                   "premises": [{"premise": cid, "role": "assumption"}]})
            seeds.append(c["hypothesis"])
        elif held[cid] != (i, c):
            tx.emit("node.updated", {"id": cid, "fields": {"state": c["state"], "props": props(c, i)}})
            seeds.append(c["hypothesis"])
    for cid in held:
        if cid not in kept:
            for edge in tx.edgesTo(cid, "confounded_by"):
                for rule in tx.rulesFor(edge["src"]):
                    if any(p["premise"] == cid for p in rule["premises"]):
                        tx.emit("rule.retired", {"id": rule["id"]})
                seeds.append(edge["src"])
            retire(cid)
    for qid in was:
        if qid not in now:
            retire(qid)
    if not tx.emitted:
        return
    because = {"kind": "book", "notebook": notebook_id}
    diff = propagate.reassess(tx, [s for s in dict.fromkeys(seeds) if s in new], because=because)
    diff["questions"] = [*diff["questions"], *propagate.summariseQuestions(tx, asked, because=because)]
    propagate.finish(tx, diff, because, raiseConsults=False)


# -- what a person decided about a hypothesis, and how its word changed ------------------------


def marks(notebook_id) -> dict:
    """`{hypothesis: {pinned, frozen, rejected, words, assessment}}`: what the record holds beside the book."""
    held = _held(notebook_id)
    out = {}
    for n in _mine(held, "claim", notebook_id) if held is not None else ():
        found = held.assessment(n["id"])
        out[n["id"]] = {"pinned": bool(n["pinned"]), "frozen": bool(n["frozen"]), "rejected": n["state"] == "rejected",
                        "words": (n["props"] or {}).get("words") or [],
                        "assessment": {"status": found["status"], "reasons": found.get("reasons") or []} if found else None}
    return out


def keep_words(notebook_id, rows) -> None:
    """The word each hypothesis carries, written down when it changed: what "What changed" and a claim's history read.
    `rows`: the ledger's hypotheses. What a step is doing is no finding and is not kept."""
    import time

    from plexora.plugins.scimap.server import words

    held = _held(notebook_id)
    if held is None:
        return
    before = marks(notebook_id)
    moved = [r for r in rows if r["shown"] in words.FINDINGS and r["id"] in before and not r["frozen"]
             and ([w["shown"] for w in before[r["id"]]["words"]] or [None])[-1] != r["shown"]]
    if not moved:
        return

    def work(tx):
        for r in moved:
            step = r["steps"][-1] if r["steps"] else {}
            tx.emit("node.updated", {"id": r["id"], "fields": {"props": {"words": [
                *before[r["id"]]["words"], {"shown": r["shown"], "at": time.time(), "cell": step.get("cell_id"),
                                            "said": r["said"][:300]}][-WORDS_KEPT:]}}})

    held.transact(f"words:{notebook_id}:{held.revision()}:{_nonce()}", work, actor={"kind": "system", "name": "scimappro"})


def decide(notebook_id, hypothesis_id, action) -> None:
    """Pin, freeze or reject a hypothesis, or take that back. A person's act; the record says when."""
    from scimappro.ai._inquiry import actions

    from plexora.plugins.scimap.server.adapter import RunError

    held = _held(notebook_id)
    if held is None or hypothesis_id not in marks(notebook_id):
        raise RunError("invalid_input", "That hypothesis is no longer in the notebook.")
    if action == "restore":
        held.transact(f"restore:{hypothesis_id}:{held.revision()}", lambda tx: tx.emit(
            "node.updated", {"id": hypothesis_id, "fields": {"state": None}}), actor={"kind": "person", "name": "user"})
        return
    if action not in ("pin", "unpin", "freeze", "unfreeze", "reject"):
        raise RunError("invalid_input", "A hypothesis can be pinned, frozen or rejected.")
    actions.decide(held, hypothesis_id, action, by="user")


# -- ideas ---------------------------------------------------------------------------------------


def _idea_node(notebook_id, idea_id) -> str:
    from scimappro.ai._inquiry._text import digest

    return f"op_{digest({'notebook': notebook_id, 'idea': idea_id}, 5)}"


def _idea_rows(notebook_id, book) -> dict:
    """The written ideas of a notebook and the ones somebody acted on, as nodes: `{id: (text, kind, state, props)}`.
    What the steps suggest by rule is worked out again each time and is nobody's idea yet."""
    out = {}
    started, dismissed = book.get("started") or {}, set(book.get("dismissed") or ())
    ideas = {i["id"]: i for i in book.get("ideas") or ()}
    for idea_id in dict.fromkeys([*ideas, *started, *(d for d in dismissed if d in (book.get("past") or {}))]):
        idea, was = ideas.get(idea_id) or {}, started.get(idea_id) or {}
        text = idea.get("text") or was.get("text") or (book.get("past") or {}).get(idea_id)
        if not text:
            continue
        state = "taken_up" if was else "dismissed" if idea_id in dismissed else "open"
        out[_idea_node(notebook_id, idea_id)] = (text, idea.get("kind") or was.get("kind"), state, {
            "notebook": notebook_id, "idea": idea_id, "why": idea.get("why"), "tool": idea.get("tool"),
            "steps": list(idea.get("basis") or was.get("basis") or ()), "sources": list(idea.get("sources") or ()),
            "written_by": idea.get("by") or was.get("by"), "hypothesis": was.get("hypothesis")})
    return out


def keep_ideas(notebook_id, book) -> None:
    """The notebook's ideas in its study's record, where the study's other notebooks and its later work find them. The
    notebook keeps the working copy (`ideas.load`): nothing here is read back into it."""
    from plexora.plugins.scimap.server import store, study

    rows = _idea_rows(notebook_id, book)
    if not study.available() or not store.exists(notebook_id) or not (rows or study.of(notebook_id)):
        return
    held = study.store_of(study.ensure(notebook_id))
    if all(_same_idea(held.node(i), row) for i, row in rows.items()) and not _gone_ideas(held, notebook_id, rows):
        return
    held.transact(f"ideas:{notebook_id}:{held.revision()}:{_nonce()}", lambda tx: write_ideas(tx, notebook_id, rows),
                  actor={"kind": "system", "name": "scimappro"})


def _same_idea(node, row) -> bool:
    text, _kind, state, props = row
    return node is not None and not node.get("retired_rev") and (node["text"], node["state"]) == (text, state) \
        and all((node.get("props") or {}).get(k) == v for k, v in props.items())


def _gone_ideas(reader, notebook_id, rows) -> list:
    return [n["id"] for n in reader.nodes("opportunity")
            if (n.get("props") or {}).get("notebook") == notebook_id and n["id"] not in rows]


def write_ideas(tx, notebook_id, rows) -> None:
    from scimappro.ai._inquiry import actions

    for node_id, row in rows.items():
        text, kind, state, props = row
        if tx.nodeRow(node_id) is None:
            tx.emit("opportunity.created", {"id": node_id, "type": "opportunity", "kind": kind, "title": text[:200],
                                            "text": text, "state": state, "props": props,
                                            "by": _actor({"kind": "assistant" if props["written_by"] == "assistant" else "person"})
                                            if props["written_by"] != "steps" else {"kind": "system", "name": "scimappro"}})
        elif not _same_idea(tx.node(node_id), row):
            tx.emit("node.updated", {"id": node_id, "fields": {"title": text[:200], "text": text, "state": state,
                                                               "props": props, "retired": False}})
        claim = tx.node(props["hypothesis"]) if props["hypothesis"] else None
        asked = ((claim or {}).get("props") or {}).get("book", {}).get("question")
        if asked and tx.node(asked) is not None and tx.edge(node_id, asked, "became") is None:
            actions._edge(tx, node_id, asked, "became")  # noqa: SLF001
    for node_id in _gone_ideas(tx, notebook_id, rows):
        tx.emit("node.updated", {"id": node_id, "fields": {"retired": True}})


def _stop(q) -> str | None:
    return "paused_by_user_or_budget" if q.get("state") == "closed" else None


def _actor(by) -> dict:
    kind = (by or {}).get("kind") or "person"
    out = {"kind": "person" if kind == "person" else "model", "name": "user" if kind == "person" else "assistant"}
    if (by or {}).get("conversation"):
        out["conversation"] = by["conversation"]
    return out


def _fields(h, facts) -> dict:
    """What a hypothesis is about, for the record: read from its declared test where it has one (the row, the groups,
    the way it should go), else from its words with the notebook's own names."""
    from scimappro.ai._inquiry import identity

    from plexora.plugins.scimap.server.questions import MORE

    test = h.get("test")
    vocabulary = {"markers": facts["markers"], "populations": facts["populations"], "levels": facts["levels"],
                  "extra": []}
    scope = {"dataset": facts["dataset"]}
    if not test:
        return identity.normalise(h["text"], {"scope": scope}, vocabulary=vocabulary, modality=facts["modality"])
    row, between = test["row"], test.get("between")
    up = test["expect"] in MORE
    if test["expect"] in ("closer_together", "farther_apart") and test["tool"] == "distance":
        up = not up  # closer is less of it
    fields = {"subject": row[0], "object": row[1] if len(row) > 1 else "", "direction": "up" if up else "down",
              "relation": "difference" if between else "proximity", "scope": scope}
    if between:
        others = [v for v in facts["levels"].get(between["by"]) or () if v != test["group"]]
        scope.update(comparator=between["by"], unit=between.get("replicate") or facts["patient_column"] or facts["unit"],
                     contrast={"higher": test["group"], **({"lower": others[0]} if len(others) == 1 else {})})
    return identity.normalise(h["text"], fields, vocabulary=vocabulary, modality=facts["modality"])
