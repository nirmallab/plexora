"""A notebook's questions, kept in its study's record: the only place they are kept.

`questions.py` works on a **book**: `{questions, hypotheses, critiques}`, plain JSON. This module is where the book
lives. Each part of it is a node of the study's record (`study.store_of`), so what a person asked in a notebook is
the same question the research works on, and there is one record, not two:

    question     a `question` node, serving the study's objective when it has one
    hypothesis   a `claim` of kind `hypothesis`, with what its declared test is about (`_fields`)
    rival        `alternative_to` the question's main hypothesis: neither settles while the other stands
    objection    an open `assumption` under the claim: it holds the claim at weak until addressed

Each part's own fields are named props of its node (`FIELDS`), beside the record's (`notebook`, `order`, `words`,
`verdict`). `load` builds the book back; `change` writes the differences as one revision.

A notebook file from before studies keeps its questions in its meta (`META_KEY`): the first time it is opened they
are taken into the record once and the meta key is removed (`_taken_in`).

A notebook's ideas live here too, once: each written idea, and each one somebody acted on, is an `opportunity` node
(`IDEA_PROPS`), with a `became` edge to the question it turned into. `ideas.py` keeps only what is not memory (the
round in progress, its papers and searches) in the notebook's meta.

Every hypothesis's word is the engine's (`plexora.intelligence.belief.shown.word`): what its declared test earned is
kept on its claim (`keep_verdicts`), and every reader takes the word from there.
"""

from __future__ import annotations

import copy

META_KEY = "questions"
#: Changes of its word kept with a hypothesis.
WORDS_KEPT = 30
#: Each part's own fields, kept as props of its node. The record's own props of these nodes are not the book's.
FIELDS = {
    "question": ("by", "at", "state", "note", "answer", "turns", "stopped"),
    "claim": ("question", "role", "by", "at", "test", "ran", "error", "short", "earlier", "from_samples", "without", "noticed"),
    "assumption": ("hypothesis", "by", "at", "state", "note", "addressed_by", "addressed_at"),
}
#: A part's place in its book: also what tells the book's nodes from the record's others.
ORDER = "order"


def empty() -> dict:
    return {"questions": [], "hypotheses": {}, "critiques": []}


def _taken_in(notebook_id, held) -> dict | None:
    """The questions of a notebook file from before studies (its meta), once: None when there are none, or the
    record already has this notebook's questions."""
    from plexora.plugins.scimap.server import store

    if held.preference(_key(notebook_id)) is not None:
        return None
    old = store.get_meta(notebook_id, META_KEY, None)
    return _known({**empty(), **old}) if isinstance(old, dict) and old.get("questions") else None


def _known(book) -> dict:
    """A book from elsewhere (an old notebook file, an export) with only the fields this version keeps."""
    def kept(part, kind):
        return {k: v for k, v in part.items() if k in ("id", "text", "hypotheses", *FIELDS[kind])}

    return {"questions": [kept(q, "question") for q in book.get("questions") or ()],
            "hypotheses": {k: kept(h, "claim") for k, h in (book.get("hypotheses") or {}).items()},
            "critiques": [kept(c, "assumption") for c in book.get("critiques") or ()]}


def _held(notebook_id):
    """The record that has this notebook's questions, or None before it has any."""
    from plexora.plugins.scimap.server import study

    study_id = study.of(notebook_id)
    if study_id is None:
        return None
    held = study.store_of(study_id)
    return held if held.preference(_key(notebook_id)) is not None else None


def _key(notebook_id) -> str:
    return f"notebook:{notebook_id}"


def load(notebook_id) -> dict:
    from plexora.plugins.scimap.server import store

    held = _held(notebook_id)
    if held is not None:
        return read(held, notebook_id)
    old = store.get_meta(notebook_id, META_KEY, None) if store.exists(notebook_id) else None
    if isinstance(old, dict) and old.get("questions"):
        change(notebook_id, lambda book: None)  # taken into the record, once
        held = _held(notebook_id)
        return read(held, notebook_id) if held is not None else empty()
    return empty()


def change(notebook_id, fn):
    """`fn(book)` applied to the notebook's book; what it returns. Nothing is written when `fn` raises."""
    from plexora.plugins.scimap.server import store, study

    if not store.exists(notebook_id):
        raise store.UnknownNotebook(notebook_id)
    said = {}
    held = study.store_of(study.ensure(notebook_id))
    first = _taken_in(notebook_id, held)

    def revise(tx):
        before = read(tx, notebook_id)
        book = copy.deepcopy(first if first is not None else before)
        said["out"] = fn(book)
        write(tx, notebook_id, before, book)

    held.transact(f"book:{notebook_id}:{held.revision()}:{_nonce()}", revise, actor={"kind": "person", "name": "user"})
    if first is not None or store.get_meta(notebook_id, META_KEY, None) is not None:
        store.drop_meta(notebook_id, META_KEY)
    return said.get("out")


def put(notebook_id, book) -> None:
    """A book that came from elsewhere (a notebook file, a copy, another study): its parts are written over the ones
    with the same ids and added beside the others. Parts whose ids the study already uses for another notebook get
    new ones."""
    from plexora.plugins.scimap.server import study

    held = study.store_of(study.ensure(notebook_id))
    book = _apart(held, notebook_id, _known(book))

    def merge(now):
        came = copy.deepcopy(book)
        ids = {q["id"] for q in came["questions"]}
        now["questions"] = [q for q in now["questions"] if q["id"] not in ids] + came["questions"]
        now["hypotheses"] = {**{k: v for k, v in now["hypotheses"].items() if k not in came["hypotheses"]},
                             **came["hypotheses"]}
        cids = {c["id"] for c in came["critiques"]}
        now["critiques"] = [c for c in now["critiques"] if c["id"] not in cids] + came["critiques"]
        # A question keeps the hypotheses that came with it and the ones it had here.
        for q in now["questions"]:
            q["hypotheses"] = [h for h, said in now["hypotheses"].items() if said["question"] == q["id"]]

    change(notebook_id, merge)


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
            and isinstance((n.get("props") or {}).get(ORDER), int)]


def _own(node, kind) -> dict:
    """A part's own fields, as its node keeps them."""
    props = node.get("props") or {}
    return {k: copy.deepcopy(props[k]) for k in FIELDS[kind] if k in props}


def read(reader, notebook_id) -> dict:
    book = empty()
    # In the order they were made: nodes of one revision come sorted by id, the book has its own order.
    by = lambda n: n["props"].get(ORDER) or 0  # noqa: E731
    for n in sorted(_mine(reader, "claim", notebook_id), key=by):
        book["hypotheses"][n["id"]] = {**_own(n, "claim"), "id": n["id"], "text": n["text"]}
    for n in sorted(_mine(reader, "question", notebook_id), key=by):
        book["questions"].append({**_own(n, "question"), "id": n["id"], "text": n["text"], "hypotheses": [
            h for h, said in book["hypotheses"].items() if said.get("question") == n["id"]]})
    for n in sorted(_mine(reader, "assumption", notebook_id), key=by):
        book["critiques"].append({**_own(n, "assumption"), "id": n["id"], "text": n["text"]})
    return book


def write(tx, notebook_id, before, after) -> None:
    """The differences between two books, as events of one revision."""
    from plexora.intelligence.record import actions, propagate, study as research

    from plexora.plugins.scimap.server import door

    if tx.preference(_key(notebook_id)) is None:
        tx.emit("preference.set", {"key": _key(notebook_id), "value": {"joined_at": tx.at}, "by": {"kind": "system"}})
    seeds, asked = [], []

    def props(said, order, kind):
        unknown = set(said) - {"id", "text", "hypotheses", *FIELDS[kind]}
        if unknown:
            raise ValueError(f"a {kind} of the book has no field {sorted(unknown)}: add it to record.FIELDS")
        return {"notebook": notebook_id, ORDER: order, **{k: said[k] for k in FIELDS[kind] if k in said}}

    def gone(node_id, kind, body) -> list:
        """The part's own fields its node has and the book no longer does."""
        node = tx.node(node_id)
        return [k for k in FIELDS[kind] if k in ((node or {}).get("props") or {}) and k not in body]

    def make(event, node):
        """A new node, or the one it was before it was removed (a question put back with its id)."""
        if tx.nodeRow(node["id"]) is None:
            tx.emit(event, node)
            return
        fields = {k: node[k] for k in ("title", "text", "state", "props")}
        kind = {"question": "question", "claim": "claim", "assumption": "assumption"}[node["type"]]
        fields["drop_props"] = gone(node["id"], kind, node["props"])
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
        body = props(q, i, "question")
        if qid not in was:
            make("question.created", {"id": qid, "type": "question", "title": q["text"][:200], "text": q["text"],
                                       "state": _stop(q), "props": body, "by": _actor(q.get("by"))})
            research.pursue(tx, qid)
            asked.append(qid)
        elif was[qid] != (i, q):
            fields = {"props": body, "state": _stop(q), "drop_props": gone(qid, "question", body)}
            if was[qid][1]["text"] != q["text"]:
                fields.update(text=q["text"], title=q["text"][:200])
            tx.emit("node.updated", {"id": qid, "fields": fields})
            asked.append(qid)
    facts = door.vocabulary(notebook_id)
    old, new = before["hypotheses"], after["hypotheses"]
    for i, (hid, h) in enumerate(new.items()):
        body = props(h, i, "claim")
        if isinstance((h.get("test") or {}).get("declared_at"), (int, float)):
            # When its test was written down, by the clock its runs carry: the record tells its own test from a look
            # by these times, as the test and its result can reach it in one sync (`attempts._declaredBefore`).
            body["declared_at"] = h["test"]["declared_at"]
        if hid not in old:
            make("claim.created", {
                "id": hid, "type": "claim", "kind": "hypothesis", "title": h["text"][:200], "text": h["text"],
                "state": None, "by": _actor(h.get("by")), "claim": _fields(h, facts),
                "props": {**body, "role": h["role"], "generated_from": door.seen_before(notebook_id, h["at"])}})
            actions._edge(tx, h["question"], hid, "motivates")  # noqa: SLF001
            seeds.append(hid)
        elif old[hid] != h or list(old).index(hid) != i:
            fields, payload = {"props": body, "drop_props": gone(hid, "claim", body)}, {"id": hid}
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
                                           "kind": "confound", "state": c["state"], "props": props(c, i, "assumption"),
                                           "by": _actor(c.get("by"))})
            actions._edge(tx, c["hypothesis"], cid, "confounded_by")  # noqa: SLF001
            tx.emit("rule.added", {"id": f"ru_{cid}_{tx.number}", "conclusion": c["hypothesis"], "kind": "depends_on_assumption",
                                   "operator": "all", "review": "person",
                                   "premises": [{"premise": cid, "role": "assumption"}]})
            seeds.append(c["hypothesis"])
        elif held[cid] != (i, c):
            body = props(c, i, "assumption")
            tx.emit("node.updated", {"id": cid, "fields": {"state": c["state"], "props": body,
                                                           "drop_props": gone(cid, "assumption", body)}})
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
    """`{hypothesis: {pinned, frozen, rejected, words, assessment, kind, tried}}`: what the record holds beside
    the book. `kind`: what the statement rests on (`belief.kinds`); `tried`: every test run on it, the replaced
    ones included (`belief.attempts.tally`)."""
    from plexora.intelligence.belief import attempts, kinds

    held = _held(notebook_id)
    out, vouched = {}, _vouched(notebook_id) if held is not None else ()
    for n in _mine(held, "claim", notebook_id) if held is not None else ():
        found = held.assessment(n["id"])
        out[n["id"]] = {"pinned": bool(n["pinned"]), "frozen": bool(n["frozen"]), "rejected": n["state"] == "rejected",
                        "words": (n["props"] or {}).get("words") or [],
                        "kind": kinds.forClaim(held, n["id"]),
                        "tried": attempts.tally(attempts.of(held, [n["id"]], vouched=vouched)),
                        "assessment": {"status": found["status"], "reasons": found.get("reasons") or []} if found else None}
    return out


def _vouched(notebook_id) -> set:
    """The declared tests of every notebook of this study (`door.declared`)."""
    from plexora.plugins.scimap.server import door, study

    out = set()
    try:
        study_id = study.of(notebook_id)
        for one in ([n["id"] for n in study.get(study_id)["notebooks"]] if study_id else [notebook_id]):
            out |= door.declared(one)
    except Exception:  # noqa: BLE001 -- the count then reads them as not declared
        import logging

        logging.getLogger(__name__).warning("the declared tests of %s were not read", notebook_id, exc_info=True)
    return out


def tried(notebook_id) -> dict:
    """Every comparison the study has run on any of its statements, this notebook's or another's:
    `{tried, passed, against, null, declared, found, text}`, `text` being "3 of 41 comparisons passed.". A live test
    counts as its statement's word says (`belief.attempts`)."""
    from plexora.intelligence.belief import attempts

    held = _held(notebook_id)
    found = attempts.of(held, vouched=_vouched(notebook_id)) if held is not None else []
    counts = attempts.tally(found)
    return {**counts, "text": attempts.sentence(counts)}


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


def keep_verdicts(notebook_id, verdicts) -> None:
    """What each hypothesis's declared test earned (`record.verdicts`), kept on its claim when it changed: the part
    of its word the record cannot work out alone (`belief.shown.word`)."""
    from plexora.intelligence.record import verdicts as rules

    held = _held(notebook_id)
    if held is None:
        return
    moved = {}
    for n in _mine(held, "claim", notebook_id):
        if n["id"] in verdicts:
            now = rules.kept(verdicts[n["id"]])
            if (n["props"] or {}).get("verdict") != now:
                moved[n["id"]] = now
    if not moved:
        return
    held.transact(f"verdicts:{notebook_id}:{held.revision()}:{_nonce()}", lambda tx: [
        tx.emit("node.updated", {"id": hid, "fields": {"props": {"verdict": v}}}) for hid, v in moved.items()],
        actor={"kind": "system", "name": "scimappro"})


def decide(notebook_id, hypothesis_id, action) -> None:
    """Pin, freeze or reject a hypothesis, or take that back. A person's act; the record says when."""
    from plexora.intelligence.record import actions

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
    from plexora.intelligence.record._text import digest

    return f"op_{digest({'notebook': notebook_id, 'idea': idea_id}, 5)}"


#: An idea's own fields, kept as they are on its node; `basis` is kept as `steps`, `by` as `written_by` and `kind`
#: as the node's kind.
IDEA_FIELDS = ("question", "why", "tool", "shows", "params", "declared", "needs", "sources", "earlier", "about")
#: Everything an idea's node keeps of the notebook's ideas: where it sits in each list, and what was done with it.
IDEA_PROPS = (*IDEA_FIELDS, "steps", "written_by", "hypothesis", "listed", "dismissed", "past", "started")
#: The notebook's ideas that are memory: kept on the nodes, never in the notebook's meta.
IDEA_MEMORY = ("ideas", "dismissed", "started", "past")


def _idea_rows(notebook_id, book) -> dict:
    """The memory of a notebook's ideas (`IDEA_MEMORY`), as nodes: `{id: (text, kind, state, props)}`. The written
    ideas, and every idea somebody acted on. What the steps suggest by rule is worked out again each time and is
    nobody's idea until somebody acts on it."""
    out = {}
    ideas = {i["id"]: (n, i) for n, i in enumerate(book.get("ideas") or ())}
    started = book.get("started") or {}
    dismissed = {d: n for n, d in enumerate(book.get("dismissed") or ())}
    past = {p: n for n, p in enumerate(book.get("past") or {})}
    for idea_id in dict.fromkeys([*ideas, *started, *dismissed, *past]):
        listed, idea = ideas.get(idea_id) or (None, {})
        was = started.get(idea_id) or {}
        text = idea.get("text") or was.get("text") or (book.get("past") or {}).get(idea_id)
        if not text:
            continue
        state = "taken_up" if idea_id in started else "dismissed" if idea_id in dismissed else "open"
        props = {"notebook": notebook_id, "idea": idea_id, **{k: idea[k] for k in IDEA_FIELDS if k in idea},
                 "steps": list(idea.get("basis") or was.get("basis") or ()),
                 "written_by": idea.get("by") or was.get("by"), "hypothesis": was.get("hypothesis"),
                 "listed": listed, "dismissed": dismissed.get(idea_id), "past": past.get(idea_id),
                 "started": copy.deepcopy(was) if idea_id in started else None}
        props = {k: v for k, v in props.items() if v is not None or k in IDEA_FIELDS}
        out[_idea_node(notebook_id, idea_id)] = (text, idea.get("kind") or was.get("kind"), state, props)
    return out


def _idea_nodes(reader, notebook_id) -> list:
    return [n for n in reader.nodes("opportunity") if (n.get("props") or {}).get("notebook") == notebook_id
            and (n.get("props") or {}).get("idea")]


def read_ideas(reader, notebook_id) -> dict:
    """The memory of a notebook's ideas, from their nodes: `{ideas, dismissed, started, past}` as `ideas.load` has
    them."""
    nodes = _idea_nodes(reader, notebook_id) if reader is not None else []
    at = lambda key: sorted((n for n in nodes if isinstance(n["props"].get(key), int)),  # noqa: E731
                            key=lambda n: n["props"][key])
    ideas = []
    for n in at("listed"):
        props = n["props"]
        ideas.append({"id": props["idea"], "text": n["text"], "kind": n.get("kind"),
                      **{k: copy.deepcopy(props[k]) for k in IDEA_FIELDS if k in props},
                      "basis": list(props.get("steps") or ()), "by": props.get("written_by")})
    return {"ideas": ideas, "dismissed": [n["props"]["idea"] for n in at("dismissed")],
            "started": {n["props"]["idea"]: copy.deepcopy(n["props"]["started"]) for n in nodes
                        if isinstance(n["props"].get("started"), dict)},
            "past": {n["props"]["idea"]: n["text"] for n in at("past")}}


def load_ideas(notebook_id) -> dict:
    """The memory of the notebook's ideas, from its study's record."""
    from plexora.plugins.scimap.server import study

    study_id = study.of(notebook_id)
    return read_ideas(study.store_of(study_id) if study_id else None, notebook_id)


def keep_ideas(notebook_id, book) -> None:
    """The memory of the notebook's ideas (`IDEA_MEMORY` of `book`), written to its study's record: the one place
    the notebook, the study's other notebooks and its later work read them."""
    from plexora.plugins.scimap.server import store, study

    rows = _idea_rows(notebook_id, book)
    if not store.exists(notebook_id) or not (rows or study.of(notebook_id)):
        return
    held = study.store_of(study.ensure(notebook_id))
    if all(_same_idea(held.node(i), row) for i, row in rows.items()) and not _gone_ideas(held, notebook_id, rows):
        return
    held.transact(f"ideas:{notebook_id}:{held.revision()}:{_nonce()}", lambda tx: write_ideas(tx, notebook_id, rows),
                  actor={"kind": "system", "name": "scimappro"})


def _same_idea(node, row) -> bool:
    text, _kind, state, props = row
    kept = (node or {}).get("props") or {}
    return node is not None and not node.get("retired_rev") and (node["text"], node["state"]) == (text, state) \
        and all(kept.get(k) == v for k, v in props.items()) and not [k for k in IDEA_PROPS if k in kept and k not in props]


def _gone_ideas(reader, notebook_id, rows) -> list:
    return [n["id"] for n in _idea_nodes(reader, notebook_id) if n["id"] not in rows]


def write_ideas(tx, notebook_id, rows) -> None:
    from plexora.intelligence.record import actions

    for node_id, row in rows.items():
        text, kind, state, props = row
        if tx.nodeRow(node_id) is None:
            tx.emit("opportunity.created", {"id": node_id, "type": "opportunity", "kind": kind, "title": text[:200],
                                            "text": text, "state": state, "props": props,
                                            "by": _actor({"kind": "assistant" if props.get("written_by") == "assistant"
                                                          else "person"})
                                            if props.get("written_by") != "steps" else {"kind": "system", "name": "scimappro"}})
        elif not _same_idea(tx.node(node_id), row):
            kept = (tx.node(node_id) or {}).get("props") or {}
            tx.emit("node.updated", {"id": node_id, "fields": {
                "title": text[:200], "text": text, "state": state, "props": props, "retired": False,
                "drop_props": [k for k in IDEA_PROPS if k in kept and k not in props]}})
        claim = tx.node(props["hypothesis"]) if props.get("hypothesis") else None
        asked = ((claim or {}).get("props") or {}).get("question")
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
    """What a hypothesis is about, for the record: its declared test where it has one (the row, the groups, the way it
    should go), and then its words are not read; else its words with the notebook's own names."""
    from plexora.intelligence.record import identity

    from plexora.plugins.scimap.server.questions import MORE, NO_WAY, SAME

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
    either = test["expect"] in NO_WAY
    way = "none" if test["expect"] == SAME else "unknown" if either else "up" if up else "down"
    fields = {"subject": row[0], "object": row[1] if len(row) > 1 else "", "direction": way,
              "relation": "difference" if between else "proximity", "scope": scope}
    if between and either:
        scope.update(comparator=between["by"], unit=between.get("replicate") or facts["patient_column"] or facts["unit"])
    elif between:
        others = [v for v in facts["levels"].get(between["by"]) or () if v != test["group"]]
        scope.update(comparator=between["by"], unit=between.get("replicate") or facts["patient_column"] or facts["unit"],
                     contrast={"higher": test["group"], **({"lower": others[0]} if len(others) == 1 else {})})
    return identity.normalise(h["text"], fields, vocabulary=vocabulary, modality=facts["modality"], structured=True)
