"""Cards, not transcript: the study in one bounded text, for a model call.

    card(reader, question_id=..., profile=..., budget=6000)

The text holds, in this order: what the study is for, what the data is, the
question in hand with its hypotheses (each with its word, its kind and why it
stands there), what was tried, what is still in doubt, the decisions with
their reasons, what waits on the person, what is left out, and the lessons.

It is built from the record's own views (`views`, `compile`, `attempts`,
`study`, `exclusions`); no word or number in it is worked out here. When it
is longer than the budget, whole lines go in the order of `GIVES_WAY`, the
last of a section first, and the card says what it left off. A sentence is
never cut. The question goes last of all.
"""

from __future__ import annotations

from ..belief import attempts, kinds, shown
from ..profile import infer, retrieve
from ..profile._say import ended, sentences, whole
from ..record import assess, exclusions, lookagain, study, views
from ..record import compile as compiled

BUDGET = 6_000
#: One entry's length: whole sentences up to this many characters, and always the first.
LINE_CHARS = 420
#: The most lines of a section, whatever the budget; the card counts the others.
MOST = {"hypotheses": 8, "others": 5, "tried": 8, "doubts": 6, "decisions": 8, "tasks": 6, "left_out": 8}
TITLES = {"objective": "OBJECTIVE", "study": "THE STUDY", "question": "QUESTION", "hypotheses": "HYPOTHESES",
          "others": "OTHER OPEN QUESTIONS",
          "tried": "TRIED SO FAR", "doubts": "STILL IN DOUBT", "decisions": "DECIDED", "tasks": "WAITING ON THE PERSON",
          "left_out": "LEFT OUT", "lessons": "LESSONS"}
#: What is dropped first when the card is too long.
GIVES_WAY = ("lessons", "tasks", "decisions", "left_out", "tried", "others", "study", "doubts", "objective",
             "hypotheses", "question")
#: What a dropped line was, for the card's last line.
DROPPED = {"lessons": "lesson", "others": "other question", "tasks": "task", "decisions": "decision", "left_out": "exclusion", "tried": "line on what was tried",
           "study": "line on the data", "doubts": "doubt", "objective": "line on the objective",
           "hypotheses": "hypothesis", "question": "line of the question"}
#: The word every reader shows (`belief.shown`), said as the page says it.
WORDS = {"supported": "Supported", "one_cohort": "Supported in one cohort", "weak": "Weak", "mixed": "Mixed",
         "against": "Against", "not_shown": "Not shown", "too_little": "Too little data", "untested": "Not tested", "running": "Testing now",
         "outdated": "Out of date", "failed": "Did not run", "gone": "Step removed", "rejected": "Rejected"}


def card(reader, *, question_id=None, profile=None, budget: int = BUDGET, shared=()) -> str:
    """The study as a model reads it, at most `budget` characters.

    `question_id`: the question in hand; when None, the latest open one with a hypothesis (`in_hand`). `profile`: `profile.store.current`.
    `shared`: lessons that hold beyond their study (`lessons.Pool.shared`), read after the study's own.
    Empty for a record that holds nothing, and for a budget no sentence of the question fits in."""
    question_id = question_id or in_hand(reader)
    question = reader.node(question_id) if question_id else None
    claims = _claims(reader, question["id"]) if question else []
    made = {"objective": _objective(reader), "study": infer.lines(profile),
            "question": _question(reader, question) if question else [],
            "hypotheses": [_hypothesis(reader, c) for c in claims],
            "others": _others(reader, question["id"] if question else None),
            "tried": _tried(reader, claims), "doubts": _doubts(reader, claims if question else None),
            "decisions": _decisions(reader), "tasks": _tasks(reader), "left_out": _left_out(reader),
            "lessons": _lessons(reader, profile, question, claims, shared)}
    made = {name: [line for line in lines if line] for name, lines in made.items()}
    over = {name: len(made[name]) - most for name, most in MOST.items() if len(made[name]) > most}
    return _fit({name: lines[:MOST.get(name)] for name, lines in made.items()}, over, int(budget))


# -- to size ------------------------------------------------------------------------------------------


def _text(made, dropped) -> str:
    parts = [f"{TITLES[name]}\n" + "\n".join(made[name]) for name in TITLES if made.get(name)]
    if dropped and parts:
        parts.append(_left_off(dropped))
    return "\n\n".join(parts)


def _left_off(dropped) -> str:
    said = [f"{n} {DROPPED[name] if n == 1 else _many(DROPPED[name])}" for name in GIVES_WAY if (n := dropped.get(name))]
    return "Not shown for length: " + ", ".join(said) + "."


def _many(word) -> str:
    first, _, rest = word.partition(" ")
    first = f"{first[:-2]}es" if first == "hypothesis" else f"{first}s"
    return f"{first} {rest}".strip()


def _fit(made, dropped, budget) -> str:
    for name in GIVES_WAY:
        while made.get(name) and len(_text(made, dropped)) > budget:
            if name == "question":
                return _bare(made["question"], dropped, budget)
            made[name].pop()
            dropped[name] = dropped.get(name, 0) + 1
    return _text(made, dropped)


def _bare(lines, dropped, budget) -> str:
    """The question alone: with the note of what was left off when it fits, else without, else its first sentences."""
    for text in (f"{TITLES['question']}\n" + "\n".join(lines), lines[0]):
        if len(text) <= budget:
            noted = f"{text}\n\n{_left_off(dropped)}" if dropped else text
            return noted if len(noted) <= budget else text
    return whole(lines[0], budget)


def _line(*parts) -> str:
    """One entry of a list: the parts as sentences, cut between them; its first sentence always stays."""
    text = " ".join(ended(p) for p in parts if str(p or "").strip())
    return f"- {whole(text, LINE_CHARS) or (sentences(text) or [''])[0]}" if text else ""


# -- the sections -----------------------------------------------------------------------------------------


def _objective(reader) -> list:
    held = study.objective(reader)
    if held is None:
        return []
    props = held.get("props") or {}
    return [ended(held["text"]), ended(f"Why: {props['why']}") if props.get("why") else "",
            ended(f"It is met when: {props['success']}") if props.get("success") else ""]


def _question(reader, question) -> list:
    row = views.ledgerRow(reader, question["id"])
    # The question whole, whatever its length: the card is about it.
    out = [ended(question["text"]), ended(f"Where it stands: {row['state_words']}")]
    if row["missing"]:
        out.append(ended("Missing: " + ", ".join(str(m) for m in row["missing"][:6])))
    return out


#: A question still being worked on: not settled, either way, by the work or by a person.
UNSETTLED = ("open", "competing_explanations_remain", "awaiting_human_judgment_or_data")


def _open(reader) -> list:
    """The questions still being worked on, oldest first, each with its hypotheses."""
    out = []
    for question in reader.nodes("question"):
        if ((reader.summary(question["id"]) or {}).get("state") or "open") in UNSETTLED:
            out.append((question, _claims(reader, question["id"])))
    return out


def in_hand(reader):
    """The question in hand: the latest one still worked on that has a hypothesis. A follow-up asked in the chat ("How sure is
    that?") is a question with none, and never stands in for the research question; with none, the record's active."""
    held = [question["id"] for question, claims in _open(reader) if claims]
    return held[-1] if held else views.summary(reader)["active"]


def _others(reader, question_id) -> list:
    """The other questions still worked on that have a hypothesis, newest first: each with where it stands and its first word."""
    out = []
    for question, claims in reversed(_open(reader)):
        if question["id"] == question_id or not claims:
            continue
        row = views.ledgerRow(reader, question["id"])
        found = compiled.claimCard(reader, claims[0], rows=1)
        out.append(_line(question["text"], f"Where it stands: {row['state_words']}",
                         f"{_word(found['word'])}: {found['proposition']}", _decided(reader, claims[0], found)))
    return out


def _claims(reader, question_id) -> list:
    """The question's hypotheses, each with its rivals beside it; what a run only described is not one."""
    out = []
    for claim_id in reader.claimsOf(question_id):
        for one in [claim_id, *reader.alternativesOf(claim_id)]:
            claim = reader.claim(one)
            if claim is None or claim.get("retired_rev") or (claim.get("props") or {}).get("descriptive"):
                continue
            if claim["id"] not in out:
                out.append(claim["id"])
    return out


def _word(status) -> str:
    return WORDS.get(status, str(status).replace("_", " ").capitalize())


def _hypothesis(reader, claim_id) -> str:
    found = compiled.claimCard(reader, claim_id, rows=1)
    # The first reason is the rule that set the word; the run or claim it points at is an id, and says nothing here.
    # A declared test sets it itself, and then only what keeps the word at weak is worth saying.
    names = [str(r).partition(":")[0] for r in found["reasons"]]
    if _verdict(reader, claim_id):
        names = [r for r in names if r in shown.CAPS] if found["word"] == "weak" else []
    why = assess.words(names[:1])
    return _line(f"{_word(found['word'])} ({kinds.WORDS[kinds.forClaim(reader, claim_id)].lower()}): "
                 f"{found['proposition']}", f"Why: {why[0]['text']}" if why else "",
                 _decided(reader, claim_id, found))


def _verdict(reader, claim_id) -> dict:
    return ((reader.node(claim_id) or {}).get("props") or {}).get("verdict") or {}


def _decided(reader, claim_id, found) -> str:
    """The numbers behind the word: the declared test's own, never the adjusted p of the table it stands in, which is
    for the rows nobody asked about. A claim with no declared test: its first evidence."""
    verdict, row = _verdict(reader, claim_id), _verdict(reader, claim_id).get("row") or {}
    p = verdict.get("q") if verdict.get("q") is not None else row.get("p")
    if p is None:
        return _result(found["evidence"][0]) if found["evidence"] else ""
    said = [f"effect {_number(row['effect'])}"] if row.get("effect") is not None else []
    many = (verdict.get("family") or 1) > 1 and verdict.get("q") is not None
    said.append(f"adjusted p {_number(p)} over the whole table" if verdict.get("whole")
                else f"adjusted p {_number(p)} ({verdict['family']} tests)" if many else f"p {_number(p)}")
    if row.get("n") is not None:
        said.append(f"n {row['n']}" + (f" ({row['unit']})" if row.get("unit") else ""))
    without = ((reader.node(claim_id) or {}).get("props") or {}).get("without") if verdict["status"] == "supported" else None
    return ended(f"Its test: {', '.join(said)}") + (f" {without}" if without else "")


def _number(value) -> str:
    return f"{value:.3g}" if isinstance(value, (int, float)) else str(value)


def _result(row) -> str:
    readout = row.get("result") or {}
    said = [f"{name} {_number(readout[key])}" for key, name in (("effect", "effect"), ("q", "q")) if key in readout]
    if row.get("n") is not None:
        said.append(f"n {row['n']}" + (f" ({row['unit']})" if row.get("unit") else ""))
    old = "" if row.get("validity") == "valid" else f", and it is {row['validity']}"
    return f"The result that decides it: {row['function']}, " + ", ".join(said) + old if said else ""


def _tried(reader, claims) -> list:
    found = attempts.of(reader, claims) if claims else []
    # A run also stands behind the line that only describes it; that is no second comparison.
    every = attempts.of(reader, [c["id"] for c in reader.claims(retired=True)
                                 if not (c.get("props") or {}).get("descriptive")])
    out = []
    if found:
        counts = attempts.tally(found)
        declared = counts["declared"]
        out.append("On this question: " + attempts.sentence(counts) + (
            f" {declared} {'was' if declared == 1 else 'were'} written down as a test first." if declared else
            " None was written down as a test first."))
    if len(every) > len(found):
        out.append("In the whole study: " + attempts.sentence(attempts.tally(every)))
    for one in reversed(found):
        numbers = ", ".join(f"{key} {_number(one[key])}" for key in ("effect", "p" if one.get("declared") and one.get("p") is not None else "q") if one.get(key) is not None)
        title = (reader.node(one["claim"]) or {}).get("title") or ""
        out.append(_line(f"{one['function']}, {one['outcome']}" + (f", {numbers}" if numbers else "")
                         + ("" if one["live"] else ", since replaced"), f"On: {title}" if len(claims) > 1 else ""))
    return out


def _doubts(reader, claims) -> list:
    """The assumptions nobody has settled: of the question's hypotheses, or of the study when no question is asked."""
    if claims is None:
        held = reader.nodes("assumption")
    else:
        ids = dict.fromkeys(e["dst"] for c in claims for e in reader.edgesFrom(c, "confounded_by"))
        held = [n for i in ids if (n := reader.node(i)) is not None]
    return [_line(n["text"] or n["title"]) for n in held if (n.get("state") or "open") == "open"]


def _decisions(reader) -> list:
    out = []
    for node in reversed(reader.nodes("decision")):
        props, state = node.get("props") or {}, node.get("state") or "open"
        text = node["text"] or node["title"]
        if state == "reversed":
            out.append(_line(f"Taken back: {text}", f"Why: {props['reversed_why']}" if props.get("reversed_why") else ""))
        elif state == "open":
            out.append(_line(f"Not decided yet: {text}"))
        else:
            look = lookagain.of(reader, node).get("look_again")
            out.append(_line(text, f"Why: {props['why']}" if props.get("why") else "",
                             f"Turned down: {'; '.join(props['instead'])}" if props.get("instead") else "",
                             f"Needs another look: {look}" if look else ""))
    return out


def _tasks(reader) -> list:
    return [_line(n["title"], n["text"] if n["text"] != n["title"] else "")
            for n in reader.nodes("task") if n.get("state") == "open"]


def _left_out(reader) -> list:
    out = []
    for held in exclusions.active(reader):
        target, criterion = held.get("target") or {}, held.get("criterion") or {}
        ids = [str(i) for i in target.get("ids") or ()]
        named = ", ".join(ids[:5]) + (f" and {len(ids) - 5} more" if len(ids) > 5 else "") if ids else \
            " ".join(str(v) for v in target.values())
        rule = " ".join(_number(criterion[k]) for k in ("metric", "op", "threshold") if criterion.get(k) is not None)
        out.append(_line(f"{held['target_kind'].capitalize()} {named}" + ("" if held.get("approved")
                                                                         else " (proposed, not applied)"),
                         f"Why: {held['reason'].replace('_', ' ')}, {rule.replace('_', ' ')}", held.get("note")))
    return out


def _lessons(reader, profile, question, claims, shared=()) -> list:
    """The lessons learned on data like this, at most three: the study's own nearest the question's words first, then
    its others, then the ones other studies showed too (`shared`); each only where its scope is this study's."""
    dataset = next((d for c in claims if (d := ((reader.claim(c) or {}).get("scope") or {}).get("dataset"))), None)
    near = study.lessonsFor(reader, dataset=dataset, text=question["text"], limit=20) if question else []
    ids = {n["id"] for n in near}
    rest = [n for n in study.lessonsFor(reader, dataset=dataset, limit=50) if n["id"] not in ids]
    own = {" ".join(n["text"].split()) for n in [*near, *rest]}
    others = [n for n in shared or () if " ".join(n["text"].split()) not in own]
    return [_line(n["text"], f"Applies to: {n['props']['applies']}" if (n.get("props") or {}).get("applies") else "",
                  "Seen in other studies too." if (n.get("props") or {}).get("shared") else "")
            for n in retrieve.matching(profile, [*near, *rest, *others])]


def lessons(reader, *, profile=None, shared=()) -> list:
    """The lessons a model reads with the study, at most three, as the card lists them: for a turn's own notes."""
    return _lessons(reader, profile, None, (), shared)


__all__ = ["BUDGET", "GIVES_WAY", "card", "in_hand", "lessons"]
