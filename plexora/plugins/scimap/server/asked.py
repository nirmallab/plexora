"""What a conversation asked, kept with the notebook's questions (questions.py) without anyone writing it there.

Two ways in, one record:

    before a run    an analysis the assistant makes can carry the question it answers and what is expected of it
                    (`Expected`). They are written down before the step runs, so its result can test them.
    after a turn    `catch_up` reads the turns that ended since it last looked: a message that asked something and was
                    answered from steps is a question, with its answer and the steps that answer cites. Where the
                    assistant wrote no hypothesis, one is read from the person's own words, never from the result.

A turn is read once (`READ_KEY`), so a question the person removes stays removed. No model is called here.
"""

from __future__ import annotations

import difflib
import logging
import re
import threading

from plexora.plugins.scimap.server.adapter import RunError

log = logging.getLogger("plexora.scimap.asked")

#: The last event read of each conversation.
READ_KEY = "asked_turns"
#: Messages the page sends for the person (a run's move, an opportunity's quick check): never read as a question.
MADE_BY_PAGE = ("run", "check")
#: Steps that get the data ready: an answer rests on others.
SETUP = frozenset({"prepare", "quality", "subset", "gate", "gating", "normalize", "pca", "batch", "umap", "regions",
                   "name_groups"})
_LOCK = threading.RLock()

#: How a request leads up to its question: "can you check if", "I need to find out whether".
_LEAD = re.compile(
    r"^(?:(?:hi|hello|hey|ok|okay|so|and|now|please|also)\b[,\s]*)*"
    r"(?:(?:can|could|would|will) you\s+(?:please\s+)?|(?:i|we)(?:'d| would)? (?:need|want|like|have|am trying|are trying)"
    r"(?: you)? to\s+|need to\s+|want to\s+|let'?s\s+|help me\s+(?:to\s+)?|please\s+)?"
    r"(?:(?P<seek>find out|check|see|know|tell me|test|determine|look at|look into|figure out|understand|learn|ask|explore"
    r"|investigate|assess)\s+)?", re.I)
_WHETHER = re.compile(r"^(?:if|whether)\s+", re.I)
_ASKING = re.compile(r"^(?:is|are|was|were|do|does|did|can|could|which|what|where|who|when|why|how|has|have|whether|if)\b",
                     re.I)
#: The verb a yes-or-no question starts with, once found inside "if CD8 is higher in responders".
_VERB = re.compile(r"^((?:\S+\s+){1,8}?)(is|are|was|were|has|have|can|does|do|did)\s+(.*)$", re.I)
#: "how the tumor differs": told, not asked, so it takes no question mark ("How does ...", "How many ..." do).
_TOLD = re.compile(r"^(?:how|why|where|when)\s+(?!(?:is|are|was|were|do|does|did|can|could|will|would|should|has|have|many|much|"
                   r"far|often|close|common|likely|strong\w*|well|long)\b)", re.I)
#: A second errand after the question: "... and find out what drives it".
_ERRAND = re.compile(r",?\s+and\s+(?:then\s+)?(?:find out|check|see|tell me|show me|figure out|explain|say)\b.*$", re.I)
_APART = re.compile(r"\b(?:avoid|apart|segregat\w*|exclu\w*|away from|far from|separate\w*|repel\w*)\b", re.I)
_FEWER = re.compile(r"\b(?:less|fewer|rarer|lower|seldom)\b", re.I)


def question_in(text) -> str | None:
    """The question a message asks, in its own words; None for an instruction ("make the plot larger")."""
    said = " ".join(str(text or "").split())
    if not said:
        return None
    # The sentence that asks, where a message says more than that.
    parts = re.split(r"(?<=[.?!])\s+", said)
    for part in sorted(parts, key=lambda p: not p.endswith("?")):
        lead = _LEAD.match(part)
        rest = part[lead.end():].strip() or part
        # "Can you set it?" asks for something to be done.
        if not (_ASKING.match(rest) or part.endswith("?") and (lead["seek"] or not lead[0].strip())):
            continue
        rest = _ERRAND.sub("", rest.rstrip(" .?!"))
        if len(rest.split()) < 3:  # "Why?" is about the answer before it
            continue
        there = re.match(r"^(?:if|whether) there (is|are|was|were)\s+(.*)$", rest, re.I)
        if there:
            rest = f"{there[1]} there {there[2]}"
        whether = _WHETHER.match(rest)
        if whether:
            return _as_question(rest[whether.end():])[:500]
        return (rest[:1].upper() + rest[1:])[:499] + ("" if lead["seek"] and _TOLD.match(rest) else "?")
    return None


def _as_question(clause) -> str:
    """"CD8 is higher in responders" as "Is CD8 higher in responders?"; left a clause where that cannot be told."""
    verb = _VERB.match(clause)
    if verb:
        return f"{verb[2].capitalize()} {verb[1]}{verb[3]}?"
    first = clause.split(" and ")[0].split()
    if " and " in clause or first[:1] and first[0].endswith("s"):
        return f"Do {clause}?"
    return "Whether " + clause


# -- names, as people write them --------------------------------------------------------------


def _words(text) -> list:
    """Lower-case words without their plural: "Dendritic cells" is found as "dendritic cell"."""
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
            for w in re.findall(r"[a-z0-9+]+", str(text).casefold())]


def _alike(a, b) -> float:
    return 1.0 if a == b else difflib.SequenceMatcher(None, " ".join(a), " ".join(b)).ratio()


def named_in(text, names) -> list:
    """Which of `names` a message speaks of, in its order, typing slips allowed ("neurtrophils")."""
    words, found = _words(text), []
    for name in names:
        mine = _words(name)
        if not mine or mine == ["unknown"]:
            continue
        best = max(((_alike(words[i:i + len(mine)], mine), -i) for i in range(len(words) - len(mine) + 1)),
                   default=(0, 0))
        if best[0] >= (.8 if len(" ".join(mine)) > 5 else 1):
            found.append((-best[1], -best[0], name))
    out, taken = [], set()
    for at, _score, name in sorted(found, key=lambda f: (f[1], -len(_words(f[2])), f[0])):
        span = set(range(at, at + len(_words(name))))
        if not span & taken:  # "CD8 T cell" is not "T cell" as well
            taken |= span
            out.append((at, name))
    return [name for _, name in sorted(out)]


def spelled(text, names) -> str:
    """`text` with the slips in the names of cell types put right."""
    for name in names:
        mine = _words(name)
        spans = list(re.finditer(r"[A-Za-z0-9+]+", text))
        for i in range(len(spans) - len(mine) + 1):
            there = text[spans[i].start():spans[i + len(mine) - 1].end()]
            if _words(there) != mine and _alike(_words(there), mine) >= .8:
                right = _many(name) if there.endswith("s") else name
                text = text[:spans[i].start()] + (right[:1].upper() + right[1:] if there[:1].isupper() else right) \
                    + text[spans[i + len(mine) - 1].end():]
                break
    return text


def as_named(notebook_id, row, shown=None) -> list:
    """The cell types or markers of an expectation as the data names them, where only the ending differs."""
    from plexora.plugins.scimap.server import questions

    try:
        offered = questions.forms(notebook_id, shown)
    except Exception:  # noqa: BLE001 -- checked against the result anyway
        return [str(r) for r in row]
    names = [v for t in offered["types"] for v in t["values"]] + offered["markers"]
    out = []
    for r in row:
        same = next((n for n in names if n.casefold() == str(r).casefold()), None) \
            or next((n for n in names if _words(n) == _words(r)), None)
        out.append(same or str(r))
    return out


def _many(name) -> str:
    return name if name.endswith("s") else name + "s"


# -- before a run ------------------------------------------------------------------------------


class Expected:
    """The question an analysis answers and the hypotheses it tests, written down before it runs and followed
    until it ends."""

    def __init__(self, notebook_id, by, *, tool, params=None, between=None, only=None, question=None, hypotheses=None):
        from plexora.plugins.scimap.server import questions

        self.notebook_id, self.tool = notebook_id, tool
        self.ids, self.refused, self.cells = [], [], []
        self.params = dict(params or {})
        tests = [{"tool": tool, "params": self.params, "between": between, "only": only, "expect": one.get("expect"),
                  "group": one.get("group"), "row": as_named(notebook_id, one.get("row") or []),
                  "than": as_named(notebook_id, one.get("than") or [])} for one in hypotheses or ()]
        self.question = _question_for(notebook_id, by, question, tests)
        if not self.question:
            return
        for one, test in zip(hypotheses or (), tests):
            try:
                self.ids.append(self._declare(questions, one, test, by, self._own_question(questions, one, test, by)))
            except RunError as exc:
                self.refused.append(f"“{one.get('text')}” was not written down: {exc.message}")
        self.ids = [i for i in self.ids if i]

    def _own_question(self, questions, one, test, by) -> str:
        """The question a hypothesis is filed under: a follow-up about other cell types than the question's main
        hypothesis ("Does the same hold for CD4 T cells?") asks a question of its own, so the earlier answer stays and
        it is never filed as that question's rival. One named a rival is kept where it was asked."""
        row = {str(r).casefold() for r in test.get("row") or []}
        if one.get("role") == "rival" or not row:
            return self.question
        book = questions.load(self.notebook_id)
        q = next((q for q in book["questions"] if q["id"] == self.question), None) or {}
        mains = [{str(r).casefold() for r in (book["hypotheses"][h].get("test") or {}).get("row") or []}
                 for h in q.get("hypotheses") or [] if (book["hypotheses"].get(h) or {}).get("role") == "main"]
        mains = [m for m in mains if m]
        if not mains or row in mains:
            return self.question
        text = " ".join(str(one.get("text") or "").split())
        same = next((h for h in book["hypotheses"].values() if h["text"].casefold() == text.casefold()), None)
        if same:
            return same["question"]
        turn = [by.get("conversation"), by.get("turn")]
        made = questions.record(self.notebook_id, "question", text=text, by={**by, "kind": "person"})["question"]
        if turn[0]:
            questions.in_turn(self.notebook_id, made, turn)
            asked_then = (q.get("by") or {}).get("conversation") == turn[0] and (q.get("by") or {}).get("turn") == turn[1]
            if not asked_then:
                questions.out_of_turn(self.notebook_id, self.question, turn)
        return made

    def _declare(self, questions, one, test, by, question=None):
        question = question or self.question
        text = " ".join(str(one.get("text") or "").split())
        held = questions.load(self.notebook_id)["hypotheses"].values()
        again = questions.tested_as(self.notebook_id, test)
        if again and again["question"] == question and again["test"]["expect"] == test["expect"]:
            return again["id"]  # the same test in other words: told what the page says of it
        same = next((h for h in held if h["question"] == question and h["text"].casefold() == text.casefold()), None)
        if same and same.get("test"):
            return None  # judged by its own test already
        if same:
            questions.record(self.notebook_id, "test", hypothesis=same["id"], test=test, by=by)
            return same["id"]
        return questions.record(self.notebook_id, "hypothesis", question=question, text=text,
                                role=one.get("role"), test=test, by=by)["hypothesis"]

    def heard(self, then=None):
        """An `on_step` that ties the hypotheses to the steps that answer them, as those start."""
        from plexora.plugins.scimap.server import questions, store

        def on_step(cell_id, stage):
            if self.ids and stage in ("started", "reused"):
                cell = next((c for c in store.load(self.notebook_id)["cells"] if c["id"] == cell_id), {})
                if cell.get("tool") == self.tool or questions.compares(cell) \
                        and (self.cells or self.tool in questions._COMPARING):  # noqa: SLF001
                    self.cells.append(cell_id)
                    questions.ran(self.notebook_id, self.ids, self.cells, self.params)
            if then:
                then(cell_id, stage)

        return on_step

    def failed(self, why):
        from plexora.plugins.scimap.server import questions

        for one in self.ids:
            questions.failed(self.notebook_id, one, why)

    def _argued(self, rows) -> dict:
        try:
            return _argue(self.notebook_id, rows, self.ids)
        except Exception:  # noqa: BLE001 -- a critic never stops a verdict being told
            log.warning("the critic was not asked", exc_info=True)
            return {}

    def ended(self, said) -> dict:
        """What the run says about them, for the assistant: `{question, hypotheses, not_written}`."""
        from plexora.plugins.scimap.server import questions

        for one in self.ids:
            questions.ended(self.notebook_id, one, said)
        ids = [*self.ids, *tested_again(self.notebook_id, said, self.ids)]
        out = {"question": self.question, **_told(self.notebook_id, ids, second_look(self.notebook_id, ids), self._argued),
               "not_written": self.refused}
        return {k: v for k, v in out.items() if v}


def second_look(notebook_id, ids) -> dict:
    """A doubt the second look raised about the labels or gates a hypothesis rests on (secondlook.py) is an objection to
    it, written by code. One in some images only is answered by code too, where it can be: the test without those images
    (withoutthem.py). Where the result holds without them the objection is dealt with; else it stays open and holds the
    hypothesis's word down until somebody looks and deals with it: what cells it counted is the data's integrity, which
    sets the highest word a result may carry, whatever its p value. Asked whenever a test has run, the first time or again.
    `{hypothesis: what to say of it}`."""
    from plexora.plugins.scimap.server import questions, secondlook

    book, out, read = questions.load(notebook_id), {}, {}
    for one in ids:
        held = book["hypotheses"].get(one) or {}
        cells = [c for c in dict.fromkeys(((held.get("ran") or {}).get("cell"), (held.get("ran") or {}).get("answer"))) if c]
        if not cells:
            continue
        try:
            for c in cells:
                if c not in read:
                    read[c] = secondlook.of(notebook_id, c, whole=True)
        except Exception:  # noqa: BLE001 -- a doubt that cannot be read holds nothing down
            log.warning("the second look was not read", exc_info=True)
            continue
        names = [str(r) for r in (held.get("test") or {}).get("row") or []]
        parts = questions.name_parts(names)
        own = {n.casefold() for n in parts}    # its own cells in doubt first, then others that look like them
        mine = sorted((d for d in {d["id"]: d for c in cells for d in read[c]}.values() if _concerns(d, parts)),
                      key=lambda d: (not d.get("marker") and str(d["about"][0]).casefold() not in own, -d.get("weight", 0)))
        images = {d["where"] for d in mine if d.get("where")}
        less = _without(notebook_id, one, cells[-1], names, images, book) if images else None
        out[one] = _in_doubt(mine, less)
        said = _less_said(less) if less else None
        if said != held.get("without"):
            questions.without(notebook_id, one, said)
        _objected(notebook_id, one, mine, less, book)
    return {k: v for k, v in out.items() if v}


def _without(notebook_id, one, cell_id, names, images, book) -> dict | None:
    from plexora.plugins.scimap.server import withoutthem

    try:
        less = withoutthem.images_out(notebook_id, cell_id, names, images)
    except Exception:  # noqa: BLE001 -- not known, so the doubt stands
        log.warning("the test without the doubted images could not be worked out", exc_info=True)
        return None
    if less is not None:
        held = book["hypotheses"]
        family = sum(1 for h in held.values() if h["question"] == held[one]["question"] and h.get("ran"))
        less["holds"] = bool(less["same_way"] and less["p"] is not None and less["p"] * family <= .05)
    return less


def _objected(notebook_id, one, mine, less, book) -> None:
    """The objections of one hypothesis brought to what is doubted now: new ones raised, those answered or no longer seen
    dealt with, and one that was answered and is not any more, open again. What a person dealt with stays so."""
    from plexora.plugins.scimap.server import questions

    system = {"kind": "system"}
    had = {c["doubt"]: c for c in book["critiques"] if c["hypothesis"] == one and c.get("doubt")}
    answered = _less_said(less) if less and less["holds"] else None

    def deal(critique, note):
        questions.record(notebook_id, "addressed", critique=critique, note=note, by=system)

    for d in mine:
        old, done = had.pop(d["id"], None), answered if d.get("where") else None
        by_code = old is not None and (old.get("addressed_by") or {}).get("kind") == "system"
        if old is None or old["state"] != "open" and by_code and not done:
            made = questions.record(notebook_id, "critique", hypothesis=one, by=system, doubt=d["id"],
                                    text=f"Second look: {' '.join(str(d['seen']).split())}"[:480])["critique"]
        elif old["state"] == "open":
            made = old["id"]
        else:
            continue
        if done:
            deal(made, done)
    for old in had.values():
        if old["state"] == "open":
            deal(old["id"], "Not seen in the data any more.")


def tested_again(notebook_id, said, but=()) -> list:
    """The hypotheses whose test just ran again under a call that named none of them: what the page says of them has
    changed, so it is read again and told."""
    from plexora.plugins.scimap.server import questions

    beside = said.get("comparison") if isinstance(said.get("comparison"), dict) else {}
    ran = {held.get("cell_id") for held in (said, beside) if held.get("status") == "done" and not held.get("reused")} - {None}
    return [i for i, h in questions.load(notebook_id)["hypotheses"].items()
            if i not in but and (h.get("ran") or {}).get("answer") in ran] if ran else []


def told_again(notebook_id, said) -> dict | None:
    """The same, for a call with no question at all: `{hypotheses}`, or None."""
    ids = tested_again(notebook_id, said)
    return _told(notebook_id, ids, second_look(notebook_id, ids)) if ids else None


def _told(notebook_id, ids, doubted, argued=None) -> dict:
    """Hypotheses as the page shows them, for the assistant."""
    from plexora.plugins.scimap.server import questions

    rows = {h["id"]: h for q in questions.ledger(notebook_id)["questions"] for h in q["hypotheses"]}
    argued = argued(rows) if argued else {}
    out = {"hypotheses": [{"text": rows[i]["text"], "verdict": rows[i]["word"], "why": rows[i]["said"],
                           **({"objections": argued[i]} if argued.get(i) else {}),
                           **({"in_doubt": doubted[i]} if doubted.get(i) else {})} for i in ids if i in rows]}
    if any(rows[i]["status"] in ("supported", "against", "unsettled") for i in ids if i in rows):
        out["how_to_read"] = ("The verdicts answer the question, and the page shows them: the answer agrees with "
                              "them. Each was written down before the run, so its p-value stands by itself. The "
                              "adjusted p-values in the table are for the rows nobody asked about.")
    return out


def _concerns(doubt, names) -> bool:
    """Whether a doubt is about what a hypothesis names: its cell type (or the one its cells look like, which then lacks
    them), or a marker one of them is named for."""
    about, held = [str(a) for a in doubt.get("about") or ()], [str(n).casefold() for n in names]
    if doubt.get("marker"):
        return any(re.search(rf"(?<![\w-]){re.escape(a)}(?![\w-])", n, re.I) for a in about for n in held)
    return any(a.casefold() in held for a in about)


def _images(names) -> str:
    names = sorted(names)
    return " and ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else names[0]


def _less_said(less) -> str:
    """What the test without the doubted images gives, in a sentence."""
    out, left = _images(less["out"]), " and ".join(f"{n} {g}" for g, n in less["left"].items())
    if less["p"] is None:
        return f"Without {out} too few samples are left to test it ({left})."
    p = f"p {less['p']:.2g}, {left}"
    return f"It holds without {out} ({p})." if less.get("holds") else f"It does not hold without {out} ({p})."


def _in_doubt(mine, less) -> dict | None:
    """What the assistant is told beside a verdict whose labels or gates are in doubt."""
    if not mine:
        return None
    said = {"what": [d.get("short") or d["seen"] for d in mine[:3]]}
    return {**said, "without_those_images": _less_said(less)} if less else said


def _argue(notebook_id, rows, ids) -> dict:
    """`{hypothesis: [objection]}` from the critic, for the hypotheses that just became supported and are due
    (`critic.argue`): what else could explain each, and the run that would rule it out. Empty with the switch off."""
    from plexora.plugins.scimap.server import critic

    out = {}
    for one in ids:
        row = rows.get(one)
        if not row or row["status"] != "supported":
            continue
        made = critic.argue(notebook_id, one)
        if made and made["objections"]:
            out[one] = [{k: o.get(k) for k in ("says", "state", "rule_out") if o.get(k)} for o in made["objections"]]
    return out


def _question_for(notebook_id, by, said, tests=()) -> str | None:
    """The question `said` is (an id, or words): one that is there when it reads the same or has one of the same `tests`,
    else a new one."""
    from plexora.plugins.scimap.server import questions

    said = " ".join(str(said or "").split())
    if not said:
        return None
    who = by or {}
    turn = [who.get("conversation"), who.get("turn")]
    with _LOCK:
        held = questions.load(notebook_id)["questions"]
        found = next((q for q in held if q["id"] == said), None) \
            or next((q for q in held if _alike(_words(q["text"]), _words(said)) >= .9), None) \
            or next((q for q in held if turn[0] and turn in (q.get("turns") or [])
                     and _alike(_words(q["text"]), _words(said)) >= .6), None)
        if found is None:
            same = next((h for h in (questions.tested_as(notebook_id, t) for t in tests) if h), None)
            found = next((q for q in held if same and q["id"] == same["question"]), None)
        if found is None and re.fullmatch(r"q_[0-9a-f]+", said):
            return None
        made = found["id"] if found else questions.record(
            notebook_id, "question", text=said, by={**who, "kind": "person"})["question"]
        if turn[0]:
            questions.in_turn(notebook_id, made, turn)
        return made


# -- after a turn -------------------------------------------------------------------------------


def turns(events) -> list:
    """The finished turns in a conversation's events: what was asked, when, the steps made and cited, the answer."""
    out, now = [], None
    for e in events:
        kind = e.get("event")
        if kind == "anchor":
            now = {"turn": e.get("turn"), "text": "", "at": e.get("at"), "steps": [], "cites": [], "answer": "",
                   "origin": e.get("origin"), "question": e.get("question")}
        elif now is None:
            continue
        elif kind == "user_message":
            now.update(text=e.get("text") or "", at=e.get("at") or now["at"])
        elif kind == "step" and e.get("stage") in ("done", "reused") and e.get("cell_id") not in now["steps"]:
            now["steps"].append(e["cell_id"])
        elif kind in ("text", "done") and not e.get("agent") and str(e.get("text") or "").strip():
            now["answer"] = str(e["text"]).strip()
        elif kind == "cites":
            now["cites"] += [c for c in (e.get("steps") or {}).values() if c not in now["cites"]]
        elif kind == "stopped":
            now["stopped"] = True
        elif kind == "turn_finished":
            if now.pop("stopped", False):
                now["answer"] = ""  # what it was saying when it was stopped answers nothing
            out.append({**now, "seq": e.get("seq") or 0})
            now = None
    return out


def _answer(turn, cells) -> dict | None:
    """An answer without its step numbers (they move), whole: its limits often come last. And the steps it
    stands on."""
    from plexora.plugins.scimap.server import assistant

    text = re.sub(r"\s*" + assistant.CITED.pattern, "", turn["answer"], flags=re.I).replace("**", "")
    text = "\n\n".join(" ".join(p.split()) for p in re.split(r"\n\s*\n", text) if p.strip())
    steps = [c for c in turn["cites"] if c in cells] or [c for c in turn["steps"]
                                                         if c in cells and cells[c]["tool"] not in SETUP][-1:]
    return {"text": text[:3000], "steps": steps, "conversation": turn["conversation"], "turn": turn["turn"],
            "at": turn["at"]} if text and steps else None


def _supposed(notebook_id, turn, cells) -> tuple | None:
    """`(text, test, cell_ids)`: what a question about two cell types supposes, from its words and the names in the
    data alone. Only its direction is read; what the result says is not looked at. A question about a group of samples
    ("more in responders?") supposes a difference between groups, and only the comparison that ran can test it."""
    from plexora.plugins.scimap.server import questions, store

    for cell_id in [*turn["cites"], *turn["steps"]]:
        cell = cells.get(cell_id)
        run = (cell or {}).get("run") or {}
        if not cell or cell["tool"] != "interaction" or not run.get("run_id"):
            continue
        body = store.get_result(notebook_id, run["run_id"]) or {}
        kinds = list(dict.fromkeys(n for p in body.get("pairs") or [] for n in (p["from"], p["to"])))
        pair = named_in(turn["text"], kinds)
        if len(pair) != 2:
            continue
        way = "less" if _APART.search(turn["text"]) else "more"
        first, second = (_many(p) for p in pair)
        test = {"tool": "interaction", "params": dict(cell.get("params") or {}), "row": pair, "expect": way}
        groups = [(g["name"], v) for g in questions.forms(notebook_id)["groups"] for v in named_in(turn["text"], g["values"])]
        if groups:
            by, group = groups[0]
            compared = next((c for c in [*turn["steps"], *turn["cites"]] if (cells.get(c) or {}).get("tool") == "compare"
                             and (cells[c].get("params") or {}).get("by") == by), None)
            if compared is None:
                return None
            way = "less" if _APART.search(turn["text"]) or _FEWER.search(turn["text"]) else "more"
            said = _many(group.replace("_", " "))
            between = {"by": by, "replicate": (cells[compared].get("params") or {}).get("replicate")}
            return f"{first[:1].upper()}{first[1:]} and {second} are neighbors {way} often in {said}", \
                {**test, "expect": way, "group": group, "between": between}, [cell_id, compared]
        text = f"{first[:1].upper()}{first[1:]} and {second} are neighbors {way} often than by chance"
        return text, test, [cell_id]
    return None


#: Words before a cell type that say nothing of which: "the T cells", "do T cells", but not "cytotoxic T cells".
_PLAIN = frozenset("a all and any are between by can could did do does each few for from had has have how in is it its many more"
                   " most near nearer next of on or other our some than that the their these this those to was were which with"
                   .split())


def _further(text, name) -> bool:
    """Whether `text` says more of a cell type than its name ("cytotoxic T cells"): a kind of it, by the person's word."""
    words, mine = _words(text), _words(name)
    at = [i for i in range(len(words) - len(mine) + 1) if words[i:i + len(mine)] == mine]
    return bool(at) and all(i and words[i - 1] not in _PLAIN for i in at)


def _asked_before(notebook_id, turn, asked) -> str | None:
    """The question already here that a message asks again in other words, its answer read from the same test: it cites the
    step that test was read from and is about the same rows, by the names in the question or, where those are the person's
    own words ("killer cells"), by the first ones the answer takes them to be."""
    from plexora.plugins.scimap.server import questions

    cited = {*turn["cites"], *turn["steps"]}
    tested = [h for h in questions.load(notebook_id)["hypotheses"].values()
              if (h.get("ran") or {}).get("answer") in cited and h.get("test") and not h["test"].get("than")]
    if not tested:
        return None
    offered = questions.forms(notebook_id)
    names = list(dict.fromkeys([v for t in offered["types"] for v in t["values"]] + offered["markers"]))
    found, taken = named_in(asked, names), named_in(turn["answer"], names)
    for h in tested:
        row, by = h["test"]["row"], (h["test"].get("between") or {}).get("by")
        # "T cell" of "cytotoxic T cells" is not the data's T cells: the answer says which kind it took.
        wider = {n for n in found if n not in row and _further(asked, n)
                 and any(_words(r)[-len(_words(n)):] == _words(n) for r in row)}
        here, there = [n for n in found if n not in wider], [n for n in taken if n not in wider]
        if here != [r for r in row if r in here] or set(here) != set(row) and set(there[:len(row)]) != set(row):
            continue
        if any(g["name"] != by and named_in(asked, g["values"]) for g in offered["groups"]):
            continue  # between other groups
        return h["question"]
    return None


def _holds(notebook_id, question_id) -> bool:
    """Whether a question has an answer, and it still stands."""
    from plexora.plugins.scimap.server import questions

    q = next((q for q in questions.ledger(notebook_id)["questions"] if q["id"] == question_id), None) or {}
    answer = q.get("answer")
    return bool(answer) and not answer.get("past") and not any(s["outdated"] for s in answer["steps"])


def _keep(notebook_id, turn, cells) -> None:
    from plexora.plugins.scimap.server import questions

    mine = [turn["conversation"], turn["turn"]]
    answer = _answer(turn, cells)
    held = [q for q in questions.load(notebook_id)["questions"] if mine in (q.get("turns") or [])
            or q["id"] == turn.get("question")]
    if not held and turn.get("origin") in MADE_BY_PAGE:
        return  # what a run or a quick check was told is the page's message, never a question of the person's
    # One the turn itself wrote down with no test, as good as new.
    bare = held[0] if len(held) == 1 and not held[0]["hypotheses"] and not held[0].get("answer") \
        and [(held[0].get("by") or {}).get("conversation"), (held[0].get("by") or {}).get("turn")] == mine else None
    if answer and (bare or not held):
        asked = bare["text"] if bare else question_in(turn["text"])
        again = _asked_before(notebook_id, turn, asked) if asked else None
        if again:
            if bare:
                questions.record(notebook_id, "remove", question=bare["id"])
            questions.in_turn(notebook_id, again, mine)
            if not _holds(notebook_id, again):
                questions.answered(notebook_id, again, answer)
            return
    if not held:
        asked = question_in(turn["text"])
        if not asked or not answer:
            return
        supposed = _supposed(notebook_id, turn, cells)
        if supposed:
            asked = spelled(asked, supposed[1]["row"])
        by = {"kind": "person", "conversation": mine[0], "turn": mine[1]}
        made = _question_for(notebook_id, by, asked)
        held = [q for q in questions.load(notebook_id)["questions"] if q["id"] == made]
    for q in held:
        if answer:
            questions.answered(notebook_id, q["id"], answer)
        if q["hypotheses"] or len(held) > 1:
            continue
        supposed = _supposed(notebook_id, turn, cells)
        if supposed:
            text, test, ran = supposed
            who = {"kind": "assistant", "conversation": mine[0], "turn": mine[1]}
            made = None
            for params in (test["params"], {}):
                try:
                    made = questions.record(notebook_id, "hypothesis", question=q["id"], text=text, by=who,
                                            test={**test, "params": params}, at=turn["at"], supposed=True)
                    break
                except RunError:  # a setting only the page may make: the test is the same without it
                    continue
            if made:
                questions.ran(notebook_id, [made["hypothesis"]], ran, test["params"])


def catch_up(notebook_id) -> None:
    """Read the turns that ended since the last look. Cheap when there are none; never fails its caller."""
    from plexora.plugins.scimap.server import assistant, store

    try:
        if not assistant.exists(notebook_id) or not assistant.available()[0]:
            return
        chat = assistant.service(notebook_id)
        with _LOCK:
            read = dict(store.get_meta(notebook_id, READ_KEY, None) or {})
            before = dict(read)
            cells = None
            for row in reversed(chat.listing()):  # the oldest conversation first
                cid = row["id"]
                if chat.store.last_seq(cid) <= read.get(cid, 0):
                    continue
                for turn in turns(chat.store.events(cid, read.get(cid, 0))):
                    cells = cells or {c["id"]: c for c in store.load(notebook_id)["cells"]}
                    try:
                        _keep(notebook_id, {**turn, "conversation": cid}, cells)
                    except RunError as exc:
                        log.info("a question was not kept: %s", exc)
                    read[cid] = turn["seq"]
            if read != before:
                store.put_meta(notebook_id, READ_KEY, read)
    except Exception:  # noqa: BLE001 -- the questions that are there still show
        log.warning("the conversations could not be read for questions", exc_info=True)


__all__ = ["Expected", "as_named", "catch_up", "named_in", "question_in", "turns"]
