"""A notebook's questions: what was asked, what was expected, and what the steps say about it.

A question holds hypotheses, and a hypothesis can hold a **declared test**: the
analysis that would show it, which row of its result is meant, and which way
that row should go, written down before the analysis is run. Running it makes
ordinary steps (`agentsteps.analyze`); the person and the assistant use the same
three actions (`record`, `test`, `ledger`).

What is stored is only what someone said, in the study's record (record.py). What the
data says is worked out each time it is asked for, from the steps as they are
now, by the record's verdict rules (`plexora.intelligence.record.verdicts`), so a
rerun changes the answer and a removed step takes it away:

    supported        the declared row goes the declared way, over samples, after
                     correction for the hypotheses of the question tested with it
    against          the same, the other way
    unsettled        tested, and neither can be said
                     (a hypothesis of no difference, `expect: same`, is against when a difference passes either way,
                     and unsettled otherwise: never supported)
    too_few          fewer than three samples or patients to a group
    seen_first       the row was on the page before the test was declared: an
                     observation, which cannot be its own test
    outdated         the step it rests on is out of date
    untested, running, failed, gone

An open objection (`critique`) keeps a supported hypothesis from being called
settled until somebody marks it addressed, as the record rules. What the second
look noticed in what a hypothesis rests on lowers nothing: it is shown beside a
word that holds (`mark`) until somebody records an objection or looks at it.

The ledger lists a question that carries a hypothesis, or that somebody wrote
down on purpose (`_listed`); every reader of a hypothesis's word reads the
ledger's.
"""

from __future__ import annotations

import copy
import logging
import re
import secrets
import time

from plexora.plugins.scimap.server import record as record_of
from plexora.plugins.scimap.server.adapter import RunError

log = logging.getLogger("plexora.scimap.questions")

MAX_TEXT, MAX_QUESTIONS, MAX_HYPOTHESES = 2000, 200, 12
#: Said of a hypothesis that an idea led to: where it came from, and no more. What that means is the reader's.
FROM_THESE_SAMPLES = "This idea was read off these same samples."
#: Ideas the map shows at most: the first ones of the Ideas page.
MAP_IDEAS = 6
ROLES = ("main", "rival")
#: Ways a declared row can go: the sign of its effect.
MORE, LESS = ("more", "higher", "closer_together"), ("less", "lower", "farther_apart")
#: No direction was supposed: the test passes whichever way the row goes, and is never against for its direction.
EITHER = "different"
#: No difference was supposed: a difference that passes, either way, is against it, and none that passes leaves it not
#: shown. It is never supported: a test that finds nothing shows nothing.
SAME = "same"
#: Expectations that name no group and no way.
NO_WAY = (EITHER, SAME)


def _new(kind) -> str:
    return f"{kind}_{secrets.token_hex(3)}"


def _text(value, what) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise RunError("invalid_input", f"Write the {what} first.")
    if len(text) > MAX_TEXT:
        raise RunError("invalid_input", f"The {what} is longer than {MAX_TEXT:,} characters.")
    return text


def load(notebook_id) -> dict:
    return record_of.load(notebook_id)


def _change(notebook_id, fn):
    """`fn(book)` applied to the stored questions; what it returns."""
    return record_of.change(notebook_id, fn)


def carried(notebook_id) -> dict | None:
    """The questions as they travel with the notebook (a `.scimap` file, a copy), or None: without the
    conversations they came from, which stay on this computer."""
    book = load(notebook_id)
    if not book["questions"]:
        return None
    out = copy.deepcopy(book)
    for made in [*out["questions"], *out["hypotheses"].values(), *out["critiques"],
                 *[h["test"] for h in out["hypotheses"].values() if h.get("test")]]:
        if isinstance(made.get("by"), dict):
            made["by"] = {"kind": made["by"].get("kind") or "person"}
    for q in out["questions"]:
        q.pop("turns", None)
        q.pop("stopped", None)
        if q.get("answer"):
            q["answer"] = {k: q["answer"][k] for k in ("text", "steps", "at") if k in q["answer"]}
    return out


def put_carried(notebook_id, book) -> bool:
    """Questions that came with a notebook, kept only when whole: a file from elsewhere is read, not trusted.
    Their verdicts are not carried; they are judged again from the steps here."""
    try:
        questions, hypotheses, critiques = book["questions"], book["hypotheses"], book["critiques"]
        for q in questions:
            _text(q["text"], "question")
            if any(hypotheses[h]["question"] != q["id"] for h in q["hypotheses"]):
                return False
            answer = q.get("answer")
            if answer is not None and not (isinstance(answer["text"], str) and isinstance(answer["steps"], list)
                                           and all(isinstance(s, str) for s in answer["steps"])):
                return False
        held = {h for q in questions for h in q["hypotheses"]}
        for hid, h in hypotheses.items():
            _text(h["text"], "hypothesis")
            test, ran = h.get("test"), h.get("ran")
            whole = (test is None or (isinstance(test["row"], list) and isinstance(test["params"], dict)
                                      and isinstance(test["tool"], str) and isinstance(test.get("than") or [], list)
                                      and test["expect"] and test["declared_at"] >= 0))
            if hid != h["id"] or hid not in held or h["role"] not in ROLES or not whole \
                    or not (ran is None or isinstance(ran, dict)):
                return False
        if len(questions) > MAX_QUESTIONS or any(c["hypothesis"] not in hypotheses or not c["text"] for c in critiques):
            return False
    except (KeyError, TypeError, AttributeError, RunError):
        return False
    record_of.put(notebook_id, {k: book[k] for k in record_of.empty()})
    return True


def _question(book, question_id) -> dict:
    found = next((q for q in book["questions"] if q["id"] == question_id), None)
    if found is None:
        raise RunError("invalid_input", "That question is no longer in the notebook.")
    return found


def _hypothesis(book, hypothesis_id) -> dict:
    found = book["hypotheses"].get(str(hypothesis_id))
    if found is None:
        raise RunError("invalid_input", "That hypothesis is no longer in the notebook.")
    return found


# -- a declared test -------------------------------------------------------------------------


def _declared(notebook_id, given) -> dict | None:
    """`given` checked: a tool that tests something, the row it is about and the way it should go."""
    from plexora.plugins.scimap.server import agentsteps, bynumber, registry

    if not given:
        return None
    if not isinstance(given, dict):
        raise RunError("invalid_input", "A test is {tool, params, between, row, expect}.")
    tool = str(given.get("tool") or "")
    params = given.get("params") if isinstance(given.get("params"), dict) else {}
    agentsteps._checked(tool, params)  # noqa: SLF001
    row = given.get("row")
    row = [str(r) for r in (row if isinstance(row, (list, tuple)) else [row]) if str(r or "").strip()]
    if not row:
        raise RunError("invalid_input", "Name the row this is about: the cell type, the pair of cell types or the "
                                        "marker.")
    expect = str(given.get("expect") or "")
    if expect not in (*MORE, *LESS, *NO_WAY):
        raise RunError("invalid_input", f"The expectation is one of {', '.join((*MORE, *LESS, *NO_WAY))}.")
    between = given.get("between") if isinstance(given.get("between"), dict) and given["between"].get("by") else None
    if between:    # places in the same images: that tool's own paired test
        tool, params, between = agentsteps._compares_parts(notebook_id, tool, params, between)  # noqa: SLF001
    than = given.get("than")
    than = [str(r) for r in (than if isinstance(than, (list, tuple)) else [than]) if str(r or "").strip()][:3]
    if than:
        # Two rows inside the same images: every sample is its own control, whatever groups are compared beside it.
        return {"tool": tool, "params": params, "between": None,
                **({"only": given["only"]} if isinstance(given.get("only"), dict) and given["only"] else {}),
                "row": row[:3], "than": than, "expect": expect, "group": None,
                "why": " ".join(str(given.get("why") or "").split())[:300] or None}
    places = not between and _in_places(tool, params)
    if places and not given.get("group") and expect not in NO_WAY:
        raise RunError("invalid_input", "Name the place that should be higher or lower, as `group`.")
    of = None
    if tool == "python" and between:    # its own test, between the groups named: it is read from the table it leaves
        of, between = {"by_column": between["by"]}, None
    if tool == "python" and not between and not given.get("group") and expect not in NO_WAY:
        raise RunError("invalid_input", "Name the group of the script's table that should be higher or lower, as `group`.")
    # A Python step tests only through the table it leaves (`pystep.test_of`); until it runs, that is its declaration.
    if not between and not places and not _tests_alone(tool) and tool != "python":
        said = registry.record(tool)["name"]
        raise RunError("invalid_input", f"{said} describes the samples and tests nothing by itself: add `between`, "
                                        "the groups to compare, or what it should follow from patient to patient (\"share of "
                                        "Macrophage\", age).")
    if between and not (registry.record(tool).get("statistics") or {}).get("between_groups"):
        raise RunError("invalid_input", f"The result of {registry.record(tool)['name']} is not compared between "
                                        "groups.")
    group = str(given.get("group") or "") or None
    if between and not group and expect not in NO_WAY and _tests_alone(tool):
        between = None    # said of the result itself ("next to each other more than by chance"), which this step tests
    if between and bynumber.follows(notebook_id, between["by"]):
        # A number of each patient has no groups: more of it goes with more of the row, or with less.
        if (group or "").casefold().startswith("low") and expect not in NO_WAY:
            expect = {**dict(zip(MORE, LESS)), **dict(zip(LESS, MORE))}[expect]
        return {"tool": tool, "params": params, "between": between, "number": True, "row": row[:3], "expect": expect, "group": None,
                **({"only": given["only"]} if isinstance(given.get("only"), dict) and given["only"] else {}),
                "why": " ".join(str(given.get("why") or "").split())[:300] or None}
    if between and not group and expect not in NO_WAY:
        raise RunError("invalid_input", "Name the group that should be higher or lower.")
    only = given.get("only") if isinstance(given.get("only"), dict) and given["only"] else None
    return {"tool": tool, "params": params, "between": between, **(of or {}), **({"only": only} if only else {}),
            "row": row[:3], "expect": expect, "group": group,
            "why": " ".join(str(given.get("why") or "").split())[:300] or None}


def _seen(notebook_id, declared, before=None) -> str | None:
    """The step that already showed this row before the test was declared (`before`: when it was, if not now), or
    None: the same comparison run again on the same samples would only repeat it."""
    from plexora.plugins.scimap.server import notebooks, store

    document = store.load(notebook_id)
    made_by = {((notebooks._shown_run(c) or {}).get("effective") or {}).get("label"): c["tool"]  # noqa: SLF001
               for c in document["cells"]}
    for cell in document["cells"]:
        run = notebooks._shown_run(cell) or {}  # noqa: SLF001
        params = cell.get("params") or {}
        if not run.get("run_id") or before and (run.get("started_at") or 0) >= before:
            continue
        if declared.get("between"):
            if cell["tool"] not in _COMPARING or params.get("by") != declared["between"]["by"]:
                continue
            what = params.get("what")
            source = made_by.get(params.get("result")) if what == "result" else what
            if source != declared["tool"]:
                continue
        elif cell["tool"] != declared["tool"]:
            continue
        elif cell["tool"] in _COMPARING and params.get("by") != (declared.get("params") or {}).get("by"):
            continue    # the same rows between other groups
        body = store.get_result(notebook_id, run["run_id"])
        if declared.get("than"):
            if body and _within(notebook_id, cell, body, declared)[0]:
                return cell["id"]
            continue
        if body and find_row(tested_rows(cell["tool"], body), declared["row"]):
            return cell["id"]
    return None


_COMPARING = ("compare", "association", "survival", "mixed_model")


def _groups_by(declared) -> str | None:
    """The sample column a declared test compares by: beside the analysis (`between`), or the setting of a step that is
    itself a comparison."""
    return (declared.get("between") or {}).get("by") or declared.get("by_column") or (
        (declared.get("params") or {}).get("by") if declared.get("tool") in _COMPARING else None)


def compares(cell) -> bool:
    """Whether a step tests between samples: a test of the notebook's own, or one that follows a number of theirs or
    reads every cell type at once (both run as a function)."""
    from plexora.plugins.scimap.server import acrosstypes, bynumber

    return cell.get("tool") in _COMPARING or cell.get("tool") == "function" \
        and (cell.get("params") or {}).get("function") in (acrosstypes.FUNCTION, bynumber.FUNCTION)


def _within(notebook_id, cell, body, declared) -> tuple:
    """`(row, why not)` of a test of two rows inside the same images (withinimage.py)."""
    from plexora.plugins.scimap.server import withinimage

    try:
        return withinimage.row(notebook_id, cell, body, declared["row"], declared["than"]), None
    except RunError as exc:
        return None, exc.message
    except Exception as exc:  # noqa: BLE001 -- a result that cannot be read is no verdict
        return None, f"The two could not be compared: {exc}"


def _tests_alone(tool) -> bool:
    """Whether the step's own result is a test over samples: the statistics steps, and interaction (against
    chance, across images)."""
    from plexora.plugins.scimap.server import tools

    return tool in tools.STAT_TOOLS or tool == "interaction"


def _in_places(tool, params) -> str | None:
    """What one place of an image is held against, when a step compares two inside every image (each its own control)."""
    params = params or {}
    if tool == "composition" and params.get("split_by") and params.get("against") not in (None, "", []):
        return str(params["against"])
    if tool == "expression" and params.get("target") not in (None, "", []) and params.get("reference") not in (None, "", []):
        return str(params["reference"])
    return None


def expectation(test) -> str | None:
    """The declared test in words."""
    from plexora.plugins.scimap.server import registry

    if not test:
        return None
    row = test["row"]
    pair = len(row) > 1
    what = f"{row[0]} next to {row[1]}" if pair and test["tool"] == "interaction" else " and ".join(row)
    if test.get("only"):
        what += " in " + ", ".join(v for values in test["only"].values() for v in values)
    way = {"more": "more", "less": "less", "higher": "higher", "lower": "lower", "closer_together": "closer together",
           "farther_apart": "farther apart"}.get(test["expect"])
    if test["expect"] == SAME:
        by = registry.record(test["tool"])["name"].lower()
        if test.get("than"):
            return f"{what}: no different from {' and '.join(test['than'])} in the same images, by {by}"
        if test.get("number"):
            return f"{what}: does not go with {test['between']['by']}, by {by}"
        if test.get("between"):
            return f"{what}: no difference between {test['between']['by']} groups, by {by}"
        return f"{what}: no difference, by " + ("the script's own test" if test["tool"] == "python" else by)
    if way is None:    # no direction supposed
        by = registry.record(test["tool"])["name"].lower()
        if test.get("than"):
            return f"{what}: different from {' and '.join(test['than'])} in the same images, either way, by {by}"
        if test.get("number"):
            return f"{what}: goes with {test['between']['by']}, either way, by {by}"
        if test.get("between"):
            return f"{what}: different between {test['between']['by']} groups, either way, by {by}"
        return f"{what}: different, either way, by " + ("the script's own test" if test["tool"] == "python" else by)
    if test.get("than"):
        return f"{what}: {way} than {' and '.join(test['than'])} in the same images, by " \
               f"{registry.record(test['tool'])['name'].lower()}"
    if test.get("number"):
        return f"{what}: {way} where {test['between']['by']} is higher, by {registry.record(test['tool'])['name'].lower()}"
    if test.get("between"):
        return f"{what}: {way} in {test['group']}, by {registry.record(test['tool'])['name'].lower()}, compared " \
               f"between {test['between']['by']} groups"
    against = _in_places(test["tool"], test.get("params"))
    if against:
        return f"{what}: {way} in {test['group']}" + (f" than in {against}" if against != test["group"] else "") \
            + f" of the same images, by {registry.record(test['tool'])['name'].lower()}"
    if test["tool"] == "python":
        return f"{what}: {way} in {test['group']}, by the script's own test"
    return f"{what}: {way} than chance, by {registry.record(test['tool'])['name'].lower()}"


# -- what people and the assistant say ---------------------------------------------------------


def record(notebook_id, kind, *, text=None, question=None, hypothesis=None, role=None, test=None, note=None,
           critique=None, by=None, at=None) -> dict:
    """One thing said: a `question`, a `hypothesis` on one, a `test` declared for a hypothesis, a `critique` of it,
    `addressed` (an objection dealt with), `edit`, `close`, `reopen`, `remove`. Returns the ids it made."""
    who = {k: v for k, v in (by or {"kind": "person"}).items() if k in ("kind", "conversation", "turn") and v}
    before, at = at, at or time.time()
    declared = _declared(notebook_id, test) if test else None
    if declared:
        declared["seen_in"] = _seen(notebook_id, declared, before)

    def hypothesis_of(book, q):
        if len([h for h in q["hypotheses"]]) >= MAX_HYPOTHESES:
            raise RunError("invalid_input", f"A question holds {MAX_HYPOTHESES} hypotheses at most.")
        said = _text(text, "hypothesis")
        same = next((h for h in q["hypotheses"] if book["hypotheses"][h]["text"].casefold() == said.casefold()), None)
        if same:
            return same
        made = _new("h")
        first = not any(book["hypotheses"][h]["role"] == "main" for h in q["hypotheses"])
        book["hypotheses"][made] = {
            "id": made, "question": q["id"], "text": said, "by": who, "at": at,
            "role": role if role in ROLES else ("main" if first else "rival"),
            "test": {**declared, "declared_at": at, "by": who} if declared else None, "ran": None}
        q["hypotheses"].append(made)
        return made

    def work(book):
        if kind == "question":
            if len(book["questions"]) >= MAX_QUESTIONS:
                raise RunError("invalid_input", "This notebook has too many questions; close or remove some.")
            q = {"id": _new("q"), "text": _text(text, "question"), "by": who, "at": at, "state": "open",
                 "hypotheses": []}
            book["questions"].append(q)
            return {"question": q["id"]}
        if kind == "hypothesis":
            if not question:
                raise RunError("invalid_input", "A hypothesis belongs to a question: record the question first, then "
                                                "pass its id as `question`.")
            q = _question(book, question)
            return {"question": q["id"], "hypothesis": hypothesis_of(book, q)}
        if kind == "test":
            h = _hypothesis(book, hypothesis)
            if declared is None:
                raise RunError("invalid_input", "Say which analysis would show it.")
            if h.get("ran"):
                h.setdefault("earlier", []).append({"test": h["test"], "ran": h["ran"]})
            h.update(test={**declared, "declared_at": at, "by": who}, ran=None, error=None)
            return {"question": h["question"], "hypothesis": h["id"]}
        if kind == "critique":
            h = _hypothesis(book, hypothesis)
            c = {"id": _new("o"), "hypothesis": h["id"], "text": _text(text, "objection"), "by": who, "at": at,
                 "state": "open"}
            book["critiques"].append(c)
            return {"question": h["question"], "hypothesis": h["id"], "critique": c["id"]}
        if kind == "addressed":
            c = next((c for c in book["critiques"] if c["id"] == critique), None)
            if c is None:
                raise RunError("invalid_input", "That objection is no longer in the notebook.")
            c.update(state="addressed", addressed_by=who, addressed_at=at,
                     note=" ".join(str(note or "").split())[:500] or None)
            return {"hypothesis": c["hypothesis"], "critique": c["id"]}
        if kind == "edit":
            if hypothesis:
                h = _hypothesis(book, hypothesis)
                if h.get("ran") and text and " ".join(str(text).split()) != h["text"]:
                    raise RunError("invalid_input", "This hypothesis was tested as it is worded. Add a new one "
                                                    "instead.")
                if text:
                    h["text"] = _text(text, "hypothesis")
                if role in ROLES:
                    h["role"] = role
                return {"question": h["question"], "hypothesis": h["id"]}
            q = _question(book, question)
            q["text"] = _text(text, "question")
            return {"question": q["id"]}
        if kind in ("close", "reopen"):
            q = _question(book, question)
            q.update(state="closed" if kind == "close" else "open", note=" ".join(str(note or "").split())[:500])
            return {"question": q["id"]}
        if kind == "remove":
            if hypothesis:
                h = _hypothesis(book, hypothesis)
                gone = {h["id"]}
                _question(book, h["question"])["hypotheses"].remove(h["id"])
            else:
                q = _question(book, question)
                gone = set(q["hypotheses"])
                book["questions"].remove(q)
            for one in gone:
                book["hypotheses"].pop(one, None)
            book["critiques"] = [c for c in book["critiques"] if c["hypothesis"] not in gone]
            return {"removed": sorted(gone)}
        raise RunError("invalid_input", f"There is no action called {kind}.")

    return _change(notebook_id, work)


def test(notebook_id, hypothesis_id, *, by=None, after=None, on_step=None, wait=None) -> dict:
    """Run a hypothesis's declared test: its steps are added (or run again), and the verdict read from them."""
    from plexora.plugins.scimap.server import agentsteps, store

    held = _hypothesis(load(notebook_id), hypothesis_id)
    declared = held.get("test")
    if not declared:
        raise RunError("invalid_input", "Say first which analysis would show it.")
    cells = {c["id"] for c in store.load(notebook_id)["cells"]}
    last = held.get("ran") or {}
    again = last.get("cell") if last.get("cell") in cells else None
    if not again:
        again, same = None, _same(notebook_id, declared)
        if same:  # the question's other hypotheses share the step: one run, one family
            _change(notebook_id, lambda book: _hypothesis(book, hypothesis_id).update(ran=same, error=None))
            return verdict_of(notebook_id, hypothesis_id)
    made = []

    def heard(cell_id, stage):
        if stage in ("started", "reused"):
            made.append(cell_id)
            ran(notebook_id, [hypothesis_id], made, declared["params"])
        if on_step:
            on_step(cell_id, stage)

    options = {"wait": wait} if wait else {}
    said = agentsteps.analyze(notebook_id, None if again else declared["tool"], declared["params"] or None,
                              cell_id=again, after=None if again else after, between=declared.get("between"),
                              only=None if again else declared.get("only"),
                              confirm=True, by=by, on_step=heard, **options)
    ended(notebook_id, hypothesis_id, said)
    from plexora.plugins.scimap.server import asked

    asked.second_look(notebook_id, [hypothesis_id])
    return {**verdict_of(notebook_id, hypothesis_id), "cell_id": said.get("cell_id"), "status_of_step": said["status"]}


def suggested_here(notebook_id, hypothesis_id, source=None) -> None:
    """Mark a hypothesis as read off the samples it will be tested on (`from_samples`): the ledger then says that
    only new samples would confirm it, whatever its wording becomes."""
    def fn(book):
        _hypothesis(book, hypothesis_id)["from_samples"] = dict(source or {}) or True

    _change(notebook_id, fn)


def ran(notebook_id, hypothesis_ids, cells, params) -> None:
    """The steps that test these hypotheses: the analysis first, the one their verdict is read from last."""
    def work(book):
        for one in hypothesis_ids:
            held = book["hypotheses"].get(one)
            if held is not None:
                held.update(error=None, short=False, without=None, noticed=None, ran={"cell": cells[0], "answer": cells[-1], "at": time.time(),
                                                          "params": dict(params or {})})

    _change(notebook_id, work)


def ended(notebook_id, hypothesis_id, said) -> None:
    """How the analysis that tests a hypothesis ended (`agentsteps.analyze`), where that was not with a result."""
    over = said if said.get("status") != "done" else (said.get("comparison") or {})
    if over.get("status") == "not_tested":
        # Too few samples and nothing to show in the test's place: no step answers it.
        _change(notebook_id, lambda book: _hypothesis(book, hypothesis_id).update(
            error=over["not_tested"], short=True, ran=None))
    elif over.get("status") not in ("done", None):
        failed(notebook_id, hypothesis_id, over.get("error") or over.get("question") or "The step did not finish.")


def without(notebook_id, hypothesis_id, said, noticed=None) -> None:
    """What its test gives on the images nothing is doubted in, and what the second look noticed in what it rests on
    (`[{id, text}]`): told with its verdict until it is run again."""
    _change(notebook_id, lambda book: _hypothesis(book, hypothesis_id).update(without=said, noticed=noticed))


def in_turn(notebook_id, question_id, turn) -> None:
    """A question a conversation's turn was about: `[conversation, turn]`."""
    def work(book):
        q = _question(book, question_id)
        if turn not in q.setdefault("turns", []):
            q["turns"].append(list(turn))

    _change(notebook_id, work)


def stopped_in(notebook_id, question_id, turn) -> None:
    """A turn about a question that the person stopped before it answered: `[conversation, turn]`."""
    def work(book):
        q = _question(book, question_id)
        if list(turn) not in q.setdefault("stopped", []):
            q["stopped"].append(list(turn))

    _change(notebook_id, work)


def _only_stopped(q, book) -> bool:
    """Whether everything about a question was written in turns the person stopped before an answer: nobody parked it,
    and nobody went on with it. A hypothesis or an objection from the page or from a later turn means somebody did."""
    turns, stopped = [list(t) for t in q.get("turns") or ()], q.get("stopped") or ()
    if not turns or q.get("answer") or not all(t in stopped for t in turns):
        return False
    said = [q, *(book["hypotheses"][h] for h in q["hypotheses"]), *(c for c in book["critiques"] if c["hypothesis"] in q["hypotheses"])]
    return all([(one.get("by") or {}).get("conversation"), (one.get("by") or {}).get("turn")] in stopped for one in said)


def out_of_turn(notebook_id, question_id, turn) -> None:
    """A turn that turned out to be about another question: it no longer answers this one."""
    def work(book):
        q = _question(book, question_id)
        q["turns"] = [t for t in q.get("turns") or [] if list(t) != list(turn)]

    _change(notebook_id, work)


def answered(notebook_id, question_id, answer) -> None:
    """What the conversation answered to a question: `{text, steps, conversation, turn, at}`, the latest one."""
    _change(notebook_id, lambda book: _question(book, question_id).update(answer=dict(answer)))


def failed(notebook_id, hypothesis_id, why) -> None:
    """A test that could not run says so on its hypothesis."""
    def work(book):
        held = book["hypotheses"].get(hypothesis_id)
        if held is not None:
            held["error"] = " ".join(str(why).split())[:500]

    _change(notebook_id, work)


def _same(notebook_id, declared) -> dict | None:
    """The run of another hypothesis declared with the same analysis, when both were declared before it ran."""
    for other in load(notebook_id)["hypotheses"].values():
        held, ran = other.get("test") or {}, other.get("ran")
        if ran and not other.get("error") and all(held.get(k) == declared.get(k) for k in ("tool", "params", "between",
                                                                                                      "only")):
            state = _answer(notebook_id, ran.get("answer"))
            if state and (state["started_at"] or 0) >= declared["declared_at"]:
                return dict(ran)
    return None


def same_test(one, other) -> bool:
    """Whether two declared tests are one: the same analysis of the same rows, read between the same groups, whichever
    way each expects it to go."""
    return bool(one and other) and all((one.get(k) or None) == (other.get(k) or None) for k in (
        "tool", "params", "between", "only", "row", "than", "group"))


def tested_as(notebook_id, given) -> dict | None:
    """The hypothesis that declares the same test as `given` (`same_test`), or None."""
    try:
        declared = _declared(notebook_id, given)
    except RunError:  # said where it is written down
        return None
    return next((h for h in load(notebook_id)["hypotheses"].values() if same_test(h.get("test"), declared)), None)


# -- what the data says ----------------------------------------------------------------------


def _answer(notebook_id, cell_id, cells=None) -> dict | None:
    """The step a verdict is read from: its state, its shown run and that run's result; None when it is gone."""
    from plexora.plugins.scimap.server import notebooks, store

    cell = next((c for c in store.load(notebook_id)["cells"] if c["id"] == cell_id), None)
    if cell is None:
        return None
    run = notebooks._shown_run(cell) or {}  # noqa: SLF001
    body = None
    if run.get("run_id"):
        try:
            body = store.get_result(notebook_id, run["run_id"]) or notebooks.summary(notebook_id, cell_id)
        except Exception:  # noqa: BLE001 -- a result that cannot be read is no verdict
            body = None
    now = (cells or {}).get(cell_id) or {}
    return {"cell": cell, "body": body, "effective": run.get("effective"), "started_at": run.get("started_at"),
            "state": now.get("state") or (cell.get("run") or {}).get("status") or "idle",
            "why": (now.get("stale") or {}).get("reason")}


def tested_rows(tool, body) -> list:
    """A tested result's rows in one form: `{label, effect, lo, hi, p, q, n, of}`, the effect signed so that zero is
    no difference and more is more in `of` (a group, or "chance"). A row compared between groups also says what more of
    its number is (`way`: "amount" or "distance"), where that is known."""
    contract = body.get("contract") or {}
    n = contract.get("n") or (body.get("unit") or {}).get("n")
    smallest = min(contract.get("per_group") or [n or 0])
    if tool == "interaction":
        across = contract.get("across_images") or {}
        return [{"label": f"{r['from']} next to {r['to']}", "names": [r["from"], r["to"]], "effect": r["log_ratio"],
                 "p": r.get("p"), "q": r.get("p_adjusted"), "n": r.get("n_replicates") or across.get("n"),
                 "smallest": across.get("n"), "of": "chance", "unit": "image", "scale": "log2",
                 "chance": contract.get("chance_model"), "together": r["log_ratio"] > 0,
                 "test": across.get("test") if r.get("p") is not None else None, "tested_unit": across.get("unit"),
                 "agree": [r.get("above"), r.get("n_images")]} for r in body.get("pairs") or []
                if r.get("log_ratio") is not None]
    if tool == "polarization":
        # Its table is one test per image; what a sentence may say is the test across the patients or images.
        across = contract.get("across") or {}
        return [{"label": f"{r['marker']} toward {r['toward']}"
                          + (f" in {r['group']}" if r.get("group") not in (None, "all") else ""),
                 "effect": r["effect"], "p": r.get("p"), "q": r.get("p_adjusted", r.get("padj")),
                 "n": r.get("n_replicates") or across.get("n") or r.get("images"), "smallest": across.get("n"),
                 "of": "chance", "unit": across.get("unit") or "image", "scale": "score"}
                for r in body.get("pairs") or [] if r.get("effect") is not None]
    unit = (body.get("unit") or {}).get("unit") or contract.get("unit") or "sample"
    if tool == "composition":
        # One place against another in the same images (an ROI, a half), or against the rest of the image.
        held = [r for r in body.get("regions") or [] if r.get("log_ratio") is not None and r.get("p") is not None]
        one = len({r["region"] for r in held}) < 2
        return [{"label": r["type"] if one else f"{r['type']} in {r['region']}", "effect": r["log_ratio"], "lo": r.get("low"),
                 "hi": r.get("high"), "p": r["p"], "q": r.get("p_adjusted"), "n": r["n"], "smallest": r["n"], "unit": unit,
                 "of": r["region"], "place": r["region"], "against": contract.get("reference") or "the whole image",
                 "scale": "log2"} for r in held]
    table = body.get("table") or {}
    at = {c["key"]: i for i, c in enumerate(table.get("columns") or [])}
    if tool == "expression" and contract.get("target") and {"logFC", "pval", "nPairs"} <= set(at):
        inside = contract.get("within")
        return [{"label": f"{r[0]} in {r[at[inside]]}" if inside in at else str(r[0]), "effect": r[at["logFC"]], "p": r[at["pval"]],
                 "q": r[at["pval_adj"]] if "pval_adj" in at else None, "n": r[at["nPairs"]], "smallest": r[at["nPairs"]], "unit": unit,
                 "of": contract["target"], "place": contract["target"], "against": contract["reference"], "scale": "difference"}
                for r in table.get("rows") or [] if r[at["logFC"]] is not None and r[at["pval"]] is not None]
    if body.get("within"):
        held = body["within"]
        return [{"label": f"{r[0]} in {r[at[held['column']]]}", "effect": r[at["logFC"]], "p": r[at["pval"]], "q": r[at["pval_adj"]],
                 "n": (r[at["nReference"]] or 0) + (r[at["nTarget"]] or 0), "smallest": min(r[at["nReference"]] or 0, r[at["nTarget"]] or 0),
                 "unit": (body.get("unit") or {}).get("unit") or "sample", "of": held["target"], "against": held["reference"],
                 "scale": held["scale"], "groups": 2} for r in table.get("rows") or [] if r[at["logFC"]] is not None]
    if body.get("follows"):
        return [{"label": str(r[0]), "effect": r[at["statistic"]], "p": r[at["pval"]], "q": r[at["pval_adj"]],
                 "n": r[at["nSamples"]], "smallest": r[at["nSamples"]], "unit": (body.get("unit") or {}).get("unit") or "sample",
                 "of": None, "size": f"rank correlation {r[at['statistic']]:+.2f} with {body['follows']}"}
                for r in table.get("rows") or [] if r[at["statistic"]] is not None]
    groups = contract.get("groups") or []
    way = _way(body.get("spatial"))
    out = []
    for r in table.get("rows") or []:
        def value(key, r=r):
            v = r[at[key]] if key in at else None
            return float(v) if isinstance(v, (int, float)) else None

        row = {"label": str(r[0]), "p": value("p"), "q": value("padj"), "n": n, "smallest": smallest, "unit": unit,
               "way": way, "measure": str(contract.get("effect") or "") or None,
               **({"held_equal": [str(c) for c in contract["adjusted"]]} if contract.get("adjusted") else {})}
        if "test" in at and r[at["test"]]:
            row["test"] = str(r[at["test"]])  # "insufficient" where there were too few samples to test
        # The group a row is about is the row's own: with three groups it differs from row to row.
        of = str(r[at["group"]]) if "group" in at and r[at["group"]] else next(
            (g for g in groups if g != contract.get("reference")), None)
        if value("effect") is not None:
            row.update(effect=value("effect"), lo=value("lo"), hi=value("hi"),
                       of=contract.get("responder") or of, against=contract.get("reference") or contract.get("non_responder"),
                       groups=len(groups), scale="log2" if "log2" in str(contract.get("effect") or "").lower()
                       or (body.get("spatial") or {}).get("logged") else "difference")
            if row["scale"] == "difference" and body.get("effect_scale") in ("points", "difference") and contract.get("adjusted"):
                # An adjusted Association's difference: in points of share, or in the feature's own unit, and said so.
                row["scale"] = "points" if body["effect_scale"] == "points" else "adjusted"
        elif value("points"):
            # No ratio where a type is all but absent from a group: the clearest difference there is.
            row.update(effect=value("points"), lo=None, hi=None, of=of, against=contract.get("reference"),
                       groups=len(groups), scale="points")
        elif value("auc") is not None:
            lo, hi = value("lo"), value("hi")
            row.update(effect=value("auc") - .5, lo=None if lo is None else lo - .5, hi=None if hi is None else hi - .5,
                       of=contract.get("responder"), against=contract.get("non_responder"), scale="separation")
            a, b = value("med_r"), value("med_o")
            if a is not None and b is not None and "%" in str(table["columns"][at["med_r"]].get("label")):
                row.update(medians=[a, b], measure="separation of shares")    # its size in words is the two shares'
        elif value("hr"):
            import math

            lo, hi = value("lo"), value("hi")
            row.update(effect=math.log2(value("hr")), lo=math.log2(lo) if lo else None, hi=math.log2(hi) if hi else None,
                       of="risk", scale="log2", smallest=contract.get("events") or n)
        else:
            continue
        out.append(row)
    return out


def _way(pairs) -> str | None:
    """What more of a compared number is: "distance" (more is farther), "amount" (more is more of it), or None where
    more of the number is less of the thing (Geary's C) or neither (a slope). From the ends the page draws its axis
    with (`resultpairs.ends`); a number that is no spatial result is an amount."""
    from plexora.plugins.scimap.server import resultpairs

    if not pairs:
        return "amount"
    low, high = resultpairs.ends(pairs)
    if (low, high) == ("closer", "farther"):
        return "distance"
    return "amount" if low.split()[0] in ("less", "fewer", "lower", "smaller") and high.split()[0] in ("more", "higher", "larger") else None


#: What joins the parts of a declared row's name: "PD-L1 in Macrophage" is "PD-L1" and "Macrophage".
_JOINS = re.compile(r",\s*|\s+(?:in|of|on|for|within|among|vs\.?|versus|against)\s+", re.IGNORECASE)


def name_parts(names) -> list[str]:
    """The parts of each name, as a label may word them apart ("PD-L1, mean in Macrophage")."""
    return list(dict.fromkeys(p.strip() for n in names for p in _JOINS.split(str(n)) if p.strip()))


def find_row(rows, names) -> dict | None:
    """The row about `names`: every one is in its label, in order where it can be, with the least left over. A name
    no label holds whole is looked for by its parts."""
    found = _find_row(rows, names)
    parts = name_parts(names)
    return found if found is not None or parts == list(names) else _find_row(rows, parts)


def _find_row(rows, names) -> dict | None:
    best = None
    for row in rows:
        left, order, ok = row["label"], [], True
        for name in sorted(names, key=len, reverse=True):
            i = left.casefold().find(name.casefold())
            if i < 0:
                ok = False
                break
            order.append((name, i))
            left = left[:i] + "\0" * len(name) + left[i + len(name):]
        if not ok:
            continue
        rest = len(re.sub(r"\0", "", left))
        places = dict(order)
        turned = len(names) > 1 and places.get(names[0], 0) > places.get(names[1], 0)
        score = (rest, turned)
        if best is None or score < best[0]:
            best = (score, row)
    return best[1] if best else None


def _no_row(body, names) -> str:
    """Why a hypothesis has no verdict: its row is there and was not tested, or it is not there."""
    from plexora.plugins.scimap.server import agentsteps

    held = agentsteps.found_rows(body, names)
    if not held["rows"] and name_parts(names) != list(names):
        held = agentsteps.found_rows(body, name_parts(names))
    said = " and ".join(names)
    if not held["rows"]:
        return f"The result has no row for {said}."
    first = dict(zip(held["columns"], held["rows"][0]))
    row = "; ".join(f"{c}: {v}" for c, v in first.items() if v not in (None, ""))
    if _tested(first):
        return f"{said} is in the result and was tested, but its row could not be matched to the declared test. Its row: {row[:400]}."
    if _short(first):
        return f"{said} is in the result and was not tested: too few samples have a value for it. Its row: {row[:400]}."
    return f"{said} is in the result and was not tested. Its row: {row[:400]}."


def _tested(row: dict) -> bool:
    """Whether a row carries a p value."""
    return any(isinstance(v, (int, float)) for c, v in row.items() if re.fullmatch(r"p|p[ _-]?value|q", str(c).strip(), re.I))


def _short(row: dict) -> bool:
    """Whether a row's counts show fewer than two samples on a side."""
    counts = [v for c, v in row.items() if re.match(r"n(?:[ _]|$)", str(c).strip(), re.I)]
    return any(not isinstance(v, (int, float)) or v < 2 for v in counts)


def _verdicts(notebook_id, book, cells) -> dict:
    """Every hypothesis's verdict, with the correction of each question's family. The host finds each declared test's
    row in its step's result; what the row earns is judged by `record.verdicts`, the same rules the record keeps and
    the exported script carries."""
    from plexora.intelligence.record import verdicts as rules

    out, judged = {}, {}
    for h in book["hypotheses"].values():
        said = out[h["id"]] = {"status": "untested"}
        declared, ran = h.get("test"), h.get("ran")
        if h.get("error") and not ran:
            said.update(status="failed", why=h["error"])
            if h.get("short"):
                said.update(status="too_few", described=h["error"])
        if not declared or not ran:
            continue
        found = _answer(notebook_id, ran.get("answer"), cells)
        if found is None:
            said.update(status="gone")
            continue
        said["cell"] = ran.get("answer")
        said["cells"] = [c for c in dict.fromkeys([ran.get("cell"), ran.get("answer")]) if c]
        if h.get("error"):
            said.update(status="failed", why=h["error"])
            continue
        if found["state"] in ("queued", "running"):
            said.update(status="running")
            continue
        if not found["body"]:
            said.update(status="failed", why="The step has no result.")
            continue
        if found["body"].get("described"):
            said.update(status="outdated" if found["state"] == "outdated" else "too_few",
                        why=found["why"], described=_described(found, declared["row"]))
            continue
        if declared.get("than"):
            of = next((c for c in _cells_of(notebook_id) if c["id"] == ran.get("cell")), found["cell"])
            body = found["body"] if of["id"] == found["cell"]["id"] else (_answer(notebook_id, of["id"], cells) or {}).get("body")
            row, why = _within(notebook_id, of, body or {}, declared)
            rows = [row]
            if row is None:
                said.update(status="failed", why=why)
                continue
        else:
            rows = tested_rows(found["cell"]["tool"], found["body"])
            here = [r for r in rows if r.get("place") and r["place"] == declared.get("group")]
            row = find_row(here or rows, declared["row"])
        if row is not None and len(rows) > 1:
            row = {**row, "rows": len(rows)}
        if row is None:
            said.update(status="failed", why=_no_row(found["body"], declared["row"]))
            continue
        sign = 1 if declared["expect"] in MORE else -1
        if declared["expect"] in ("closer_together", "farther_apart") and _is_distance(declared, found):
            sign = -sign  # closer is less of it; neighbors, or a share within reach, are more
        if declared.get("group") and row.get("of") and declared["group"] != row["of"]:
            sign = -sign
        if declared["expect"] in NO_WAY:
            # No direction was supposed: the way the row went is the way looked for, so direction alone is never against.
            sign = -1 if (row.get("effect") or 0) < 0 else 1
        said.update(row=row, sign=sign, state=found["state"], why=found["why"], tool=found["cell"]["tool"],
                    seen=bool(declared.get("seen_in") or found["started_at"] and found["started_at"] < declared["declared_at"]),
                    changed=_changed(found, h, notebook_id))
        if declared["expect"] == SAME:
            said["same"] = True
        judged[h["id"]] = {**said, "question": h["question"], "populations": declared["row"],
                         "supposed": bool(declared.get("supposed"))}

    def short(hid, said):
        test = book["hypotheses"][hid]["test"]
        return _lined_up(notebook_id, test) or _short_of(said["row"], _patients(notebook_id, test, said["row"])) \
            or _by_chance_alone(said["row"])

    def turned(hid, said):
        return _turned(notebook_id, said, book["hypotheses"][hid]["test"])

    for hid, said in rules.settle(judged, short=short, turned=turned).items():
        out[hid] = {k: v for k, v in said.items() if k not in ("question", "populations", "supposed")}
        if said["status"] in ("supported", "against") and not said.get("short"):
            shared = _shared(notebook_id, book["hypotheses"][hid]["test"], said["row"])
            if shared:
                out[hid]["shared"] = shared
    _count_comparisons(out, {hid: h["question"] for hid, h in book["hypotheses"].items()})
    return out


def _count_comparisons(verdicts, question_of) -> None:
    """`comparisons` on each judged verdict: how many rows its question's hypotheses were read off. A hypothesis and
    its rival on one row of one step are one comparison: its p is not adjusted (the correction over equal p values
    leaves them as they are), and calling it "adjusted (2 tests)" set it against the step's own adjusted p."""
    by_question = {}
    for hid, v in verdicts.items():
        if v.get("row") is not None and "family" in v:
            by_question.setdefault(question_of.get(hid), {})[hid] = (v.get("cell"), v["row"].get("label"), v["row"].get("place"))
    for held in by_question.values():
        for hid in held:
            verdicts[hid]["comparisons"] = len(set(held.values()))


def _turned(notebook_id, said, declared) -> dict | None:
    """Whether the difference a hypothesis is about goes the other way in part of the samples (strata.py)."""
    from plexora.plugins.scimap.server import strata

    if not said["row"].get("against"):
        return None  # against chance, or a number of each patient: no two groups to be the other way round
    try:
        cell = next(c for c in _cells_of(notebook_id) if c["id"] == said["cell"])
        return strata.of(notebook_id, cell, declared, said["row"], said["sign"])
    except Exception:  # noqa: BLE001 -- judged without it
        return None


def _is_distance(declared, found) -> bool:
    """Whether a row's effect is of a distance, which is lower where two types are closer."""
    read = (found.get("effective") or {}).get("kwargs") or {}
    return declared["tool"] == "distance" and not str(read.get("values") or "").endswith("_within")


def _cells_of(notebook_id) -> list:
    from plexora.plugins.scimap.server import store

    return store.load(notebook_id)["cells"]


def _described(found, names) -> str:
    """What the groups look like where there were too few samples to test them, in one sentence."""
    from statistics import median

    body = found["body"]
    groups, kinds = body.get("image_groups") or {}, body.get("categories") or []
    shown = (found.get("effective") or {}).get("display") or {}
    said = []
    for name in names:
        if name not in kinds:
            continue
        k = kinds.index(name)
        per = {g: [body["pcts"][i][k] for i, image in enumerate(body["images"]) if groups.get(image) == g]
               for g in sorted(set(groups.values()))}
        said.append(f"{name}: " + ", ".join(f"{median(v):.2g}% in {g}" for g, v in per.items() if v)
                    + " (median image).")
    unit = shown.get("unit") or "image"
    return " ".join([*said, f"Described only: a test needs 3 {unit}s per group."])


def _patients(notebook_id, declared, row) -> dict | None:
    """`{group: patients}` when a test between groups counted images though the data say which patient each came
    from, several to a patient; else None. The patient is the column a person named (the study's profile), else one
    named like a patient."""
    from plexora.plugins.scimap.server import designcheck, store, tools

    by = _groups_by(declared)
    if not by or row.get("unit") != "image" or not row.get("against"):
        return None
    held = [r for r in tools._sample_rows(store.load(notebook_id)).values() if r and r.get(by)]  # noqa: SLF001

    def several(c):
        return 0 < len({r.get(c) for r in held}) < len(held)

    said = designcheck.declared(notebook_id).get("unit")
    unit = str(said) if said and str(said) != by and held and said in held[0] and several(said) else None
    if unit is None:
        unit = next((c for c in (held[0] if held else ()) if c != by and tools._UNIT_NAME.search(str(c))  # noqa: SLF001
                     and several(c)), None)
    if unit is None:
        return None
    out: dict = {}
    for r in held:
        out.setdefault(str(r[by]), set()).add(str(r.get(unit)))
    return {g: len(v) for g, v in out.items()}


def _shared(notebook_id, declared, row) -> str | None:
    """What the images of each group share, where a test counted images and no patient was found by what a person
    said or by a column's name: a count, whatever the column is called. It holds nothing down."""
    return shared_by(notebook_id, _groups_by(declared), row)


def shared_by(notebook_id, by, row) -> str | None:
    """`_shared` for a row compared between the groups of the sample column `by`."""
    from plexora.plugins.scimap.server import designcheck, store, tools

    if not by or row.get("unit") != "image" or not row.get("against"):
        return None
    try:
        rows = tools._sample_rows(store.load(notebook_id))  # noqa: SLF001
        found, across = designcheck.nested(rows, by), designcheck.crossing(rows, by)
    except Exception:  # noqa: BLE001 -- judged without it
        return None
    if not found and across:
        column, values, images, several = across[0]
        return (f"Images were counted as separate samples: {images} images share {values} values of {column}, and "
                f"{', '.join(several[:3])}{' and others' if len(several) > 3 else ''} {'is' if len(several) == 1 else 'are'} "
                f"in both {by} groups.")
    if not found:
        return None
    column, values, images = found[0]
    return (f"Images were counted as separate samples: {images} images share {values} values of {column}, each inside "
            f"one {by} group.")


def _lined_up(notebook_id, declared) -> list | None:
    """Why a difference between these groups settles less than its p: each group is its own batch, as a person said
    (`design`), or another column splits the samples the same way and nobody said what it is (`same_split`)."""
    from plexora.plugins.scimap.server import designcheck

    by = _groups_by(declared)
    try:
        found = designcheck.splits_as(designcheck.of(notebook_id), by) if by else None
    except Exception:  # noqa: BLE001 -- judged without it
        return None
    return ["design" if found["id"] == "lined_up" else "same_split", found["text"]] if found else None


#: Said of a result set against chance inside each image where the step names no chance model.
from plexora.plugins.scimap.server.headlines import INSIDE_SAID  # noqa: E402 -- said here and on a step's card


def _by_chance_alone(row) -> list | None:
    """Why a pair set against chance inside images settles nothing: `[kind, sentence]`; None for a comparison of such
    results between groups of patients, which is sound. Under shuffled labels the reason is the tissue's own clumps;
    under any other model, that none is established (SCIMAP Pro's other one is experimental, 2027-01-01)."""
    from plexora.plugins.scimap.server.headlines import EXPERIMENTAL_SAID, LABEL_SHUFFLE

    if row.get("of") != "chance":
        return None
    if not row.get("chance"):
        # Any other result set against chance inside each image and tested across them: no chance model inside an
        # image gives a sound test across patients (2027-01-01), so it leans and settles nothing.
        return ["chance", INSIDE_SAID]
    if row["chance"] != LABEL_SHUFFLE:
        return ["chance", EXPERIMENTAL_SAID]
    if row.get("together"):
        return ["chance", "Against shuffled labels, cell types that share a compartment are together more by "
                          "themselves: this alone does not show one seeks the other."]
    return ["chance_alone", "Against shuffled labels, cell types that sit in clumps are apart by themselves: this "
                            "does not show one avoids the other."]


def _short_of(row, patients) -> list | None:
    """Why a small p does not settle a hypothesis about one group: `[kind, sentence]`, or None."""
    if patients and min(patients.values()) < 3:
        fewest = min(patients, key=patients.get)
        n = patients[fewest]
        return ["patients", f"The images of {fewest} come from {n} patient{'s' if n != 1 else ''}, so this cannot "
                            "be told from a difference between patients."]
    if patients:
        return ["images", "Images of one patient were counted as separate samples. Test it with the patient as the "
                          "sample."]
    if (row.get("groups") or 0) > 2:
        return ["groups", f"The p-value is across all {row['groups']} groups: it says that some group differs, not "
                          "which."]
    return None


def _changed(found, h, notebook_id) -> bool:
    """Whether the tested step's settings are no longer the ones declared: the person changed it afterwards."""
    from plexora.plugins.scimap.server import store

    cell = next((c for c in store.load(notebook_id)["cells"] if c["id"] == (h["ran"] or {}).get("cell")), None)
    if cell is None:
        return False
    now = cell.get("params") or {}
    return any(k in now and str(now[k]) != str(v) for k, v in (h["test"]["params"] or {}).items())


def _said(h, v) -> str:
    """One sentence on what the data says about a hypothesis, with its numbers and what was counted."""
    status, row = v["status"], v.get("row")
    if status == "untested":
        return "No test declared yet." if not h.get("test") else "Declared, not run yet."
    if status == "gone":
        return "The step that tested it was removed."
    if status == "running":
        return "Its step is running."
    if status == "failed":
        return str(v.get("why") or "Its step did not run.")
    if v.get("described"):
        return v["described"] + (f" {v.get('why') or 'Something it reads has changed.'} Run it again."
                                 if status == "outdated" else "")
    n = f"{row['n']} {row['unit']}{'s' if row['n'] != 1 else ''}" if row.get("n") else "the samples"
    size = _size(row)
    from plexora.plugins.scimap.server.headlines import p_text

    p = f"p {p_text(v['q'])}" if v.get("q") is not None else "no p-value"
    if v.get("whole"):
        p = f"adjusted {p} over the {v['whole']} {'pairs' if len(h['test']['row']) > 1 else 'rows'} compared"
    elif _corrected(v) and v.get("q") is not None:
        p = f"adjusted {p} ({v['family']} tests)"
    line = f"{row['label']}: {size}, across {n}, {p}."
    if row.get("agree") and row["agree"][0] is not None:
        line = f"{row['label']}: {size}, above it in {row['agree'][0]} of {row['agree'][1]} images, {p}."
    if status == "seen_first":
        line += " It was seen before the test was declared, so it counts as an observation."
    elif v.get("short") and status != "outdated":
        line += " " + v["short"][1]
    elif v.get("shared"):
        line += " " + v["shared"]
    elif status == "too_few":
        line += " No test ran: a group has fewer than three samples."
    elif status == "outdated":
        line += f" {v.get('why') or 'Something it reads has changed.'} Run it again."
    if v.get("turns"):
        line += " " + v["turns"]["text"]
    if v.get("changed"):
        line += " The step's settings are no longer the ones declared."
    return line


def _size(row) -> str:
    if row.get("size"):
        return row["size"]
    effect, of = row["effect"], row.get("of")
    if row.get("scale") == "log2":
        times = 2 ** effect
        if of == "chance":
            return f"{times:.2g}x chance"
        if of == "risk":
            return f"{times:.2g}x the risk"
        return f"{times:.2g}x in {of} against {row.get('against')}"
    if row.get("scale") == "points":
        return f"{abs(effect):.2g} percentage points {'more' if effect > 0 else 'less'} in {of} than in {row.get('against')}"
    if row.get("scale") == "separation":
        return f"higher in {of if effect > 0 else row.get('against')} (separation {abs(effect) * 2:.2f} of 1)"
    if row.get("scale") == "score":
        return f"mean score {effect:+.2g}"
    return f"{effect:+.2g} in {of} against {row.get('against')}"


def _corrected(v) -> bool:
    """Whether a verdict's p was corrected for other comparisons of its question (`_count_comparisons`)."""
    return v.get("family", 1) > 1 and v.get("comparisons", v["family"]) > 1


def _to_date(notebook_id, shown) -> None:
    """The study's record is brought up to date wherever the questions are read (the page, a run, a job, the
    assistant), not only when the Questions page asks: one look at the notebook when nothing changed."""
    try:
        from plexora.plugins.scimap.server import door

        door.sync(notebook_id, shown)
    except Exception:  # noqa: BLE001 -- the ledger stands on the notebook's own steps
        log.warning("the study's record of %s was not brought up to date", notebook_id, exc_info=True)


def ledger(notebook_id, shown=None) -> dict:
    """Every question with its hypotheses, their verdicts, objections and what could be done next.
    `shown`: the notebook's view, when the caller has it."""
    from plexora.intelligence.belief.shown import word as shown_word
    from plexora.plugins.scimap.server import agentsteps, notebooks, words

    book = load(notebook_id)
    if not book["questions"]:
        if shown is not None:
            _to_date(notebook_id, shown)  # its steps are evidence for the study's other notebooks
        return {"questions": [], "counts": {"all": 0, "answered": 0, "open": 0, "outdated": 0}, "free": [],
                "order": [], "settled": 0}
    shown = shown or notebooks.view(notebook_id)
    cells = {c["id"]: c for c in shown["notebook"]["cells"]}
    numbers = {cid: i for i, cid in enumerate(cells, 1)}
    try:
        verdicts = _verdicts(notebook_id, book, cells)
        why = None
    except ImportError:
        verdicts, why = {h: {"status": "untested"} for h in book["hypotheses"]}, "Update SCIMAP Pro to test hypotheses."
    try:
        from plexora.plugins.scimap.server import ideas

        read_off = ideas.from_data(notebook_id)
    except Exception:  # noqa: BLE001 -- the ledger stands without the ideas
        read_off = []
    _to_date(notebook_id, shown)
    from plexora.plugins.scimap.server import profile

    past = profile.told_then(notebook_id)
    record_of.keep_verdicts(notebook_id, verdicts)
    kept, held = record_of.marks(notebook_id), record_of._held(notebook_id)
    looked_at = _looked_at(notebook_id)
    out = []
    for q in book["questions"]:
        if not _listed(q):
            continue
        rows = []
        for hid in q["hypotheses"]:
            h, v = book["hypotheses"][hid], verdicts[hid]
            h_from_idea = bool(h.get("from_samples")) or any(
                " ".join(h["text"].casefold().split()) == " ".join(t.casefold().split()) for t in read_off)
            objections = [{k: c.get(k) for k in ("id", "text", "state", "note", "by", "at")} for c in book["critiques"]
                          if c["hypothesis"] == hid]
            open_ones = [c for c in objections if c["state"] == "open"]
            row, leans, mark = v.get("row") or {}, _leans(v), kept.get(hid) or {}
            # Its test on the images nothing is doubted in, where some are (`asked.Expected`).
            without = h.get("without") if v["status"] == "supported" else None
            # One word for every reader: the record's (set aside by a person, or as it was when they froze it).
            word = shown_word(held, hid) if held is not None else "untested"
            # A word that holds never stands alone above what was noticed in what it rests on: until somebody records
            # an objection (theirs to judge), the numbers are shown beside it. They lower nothing.
            beside = [n["text"] for n in h.get("noticed") or () if n["id"] not in looked_at] \
                if word in ("supported", "one_cohort") and not objections else []
            last = (mark.get("words") or [None])[-1]
            rows.append({
                "id": hid, "text": h["text"], "role": h["role"], "by": h.get("by"), "status": v["status"],
                **words.badge(word, bool(beside)), "reason": words.why(word, v, mark.get("assessment"), held=bool(open_ones)),
                "mark": words.noticed(beside),
                # When it came to read as it does now: what was written of it before then may say otherwise.
                "since": None if word not in words.FINDINGS or word == "untested" and not last
                else last["at"] if last and last["shown"] == word else time.time(),
                "pinned": bool(mark.get("pinned")), "frozen": bool(mark.get("frozen")),
                "kind": words.kind(word, v, mark.get("kind")), "tried": mark.get("tried"),
                "held": bool(open_ones and v["status"] == "supported"), "trend": bool(leans),
                "said": " ".join(filter(None, (_said(h, v), without))), "without": without,
                "design": v["short"][1] if (v.get("short") or [None])[0] == "design" else None,
                "test": h.get("test"), "expects": expectation(h.get("test")), "objections": objections,
                "earlier": len(h.get("earlier") or ()),
                "steps": [{"cell_id": c, "number": numbers.get(c), "name": agentsteps.step_name(cells[c])}
                          for c in v.get("cells") or [] if c in cells],
                "effect": {k: row.get(k) for k in ("effect", "lo", "hi", "scale", "of", "against", "unit", "n")}
                if row else None,
                "limits": _limits(v) + ([FROM_THESE_SAMPLES] if h_from_idea else []), "from_idea": h_from_idea,
                "sign": v.get("sign"), "judged": _judged(v)})
        answer = q.get("answer")
        if answer:
            answer = {**{k: answer.get(k) for k in ("text", "conversation", "turn")}, "steps": [
                {"cell_id": c, "number": numbers[c], "name": agentsteps.step_name(cells[c]),
                 "outdated": cells[c]["state"] == "outdated"} for c in answer["steps"] if c in cells]}
            answer["past"] = past(answer["text"], q["answer"].get("at"))
            answer["untested"] = any(_described_only(notebook_id, cells[s["cell_id"]]) for s in answer["steps"])
        out.append({**{k: q.get(k) for k in ("id", "text", "by", "at", "state", "note")}, "hypotheses": rows,
                    "answer": answer, "status": _state(q, rows, answer), "trend": _trend(rows),
                    "badge": _badge(q, rows, answer), "stopped": _only_stopped(q, book), "mark": _mark(rows),
                    "few": bool(not rows and answer and answer["untested"]), "next": None})
    try:
        _nexts(notebook_id, out)
    except Exception:  # noqa: BLE001 -- the ledger stands without the next moves
        log.warning("the next moves of %s were not worked out", notebook_id, exc_info=True)
    counts ={"all": len(out), **{k: sum(q["status"] == k for q in out) for k in ("answered", "open", "outdated")}}
    try:
        from plexora.plugins.scimap.server import door

        if not door.syncing(notebook_id):  # half brought up to date, its words are not final
            record_of.keep_words(notebook_id, [h for q in out for h in q["hypotheses"]])
    except Exception:  # noqa: BLE001 -- history is kept the next time
        log.warning("the words of %s were not kept", notebook_id, exc_info=True)
    try:
        tried = record_of.tried(notebook_id)
    except Exception:  # noqa: BLE001 -- the ledger stands without the count
        log.warning("the comparisons of %s were not counted", notebook_id, exc_info=True)
        tried = None
    return {"questions": out, "counts": counts, "why": why, "tried": tried, **_order(out, book)}


#: What the Research page reads of a verdict to word its card and its evidence (cards.py). Facts of the result only.
_JUDGED = ("q", "family", "comparisons", "whole", "tool", "same", "short", "shared", "seen", "described")


def _judged(v) -> dict | None:
    row = v.get("row")
    if not row and not v.get("described"):
        return None
    return {**{k: v.get(k) for k in _JUDGED if v.get(k) is not None}, "corrected": bool(row) and _corrected(v),
            "turns": (v.get("turns") or {}).get("text"),
            "row": {k: row[k] for k in ("label", "names", "effect", "lo", "hi", "scale", "of", "against", "p", "n", "smallest",
                                        "unit", "agree", "way", "test", "groups", "place", "size", "rows", "measure",
                                        "held_equal", "medians") if row.get(k) is not None} if row else None}


def _looked_at(notebook_id) -> dict:
    """What was noticed and somebody has since looked at (`secondlook.settled`): no longer shown beside a word."""
    from plexora.plugins.scimap.server import secondlook, store

    try:
        return secondlook.settled(store.load(notebook_id))
    except Exception:  # noqa: BLE001 -- shown as it was noticed
        return {}


def _listed(q) -> bool:
    """Whether the Research page lists a question: it carries a hypothesis, or somebody put it there on purpose (a person
    on the page or with a run, the assistant with its own tool). What a conversation only passed along as the purpose of
    a step or took from a message's words (kept by earlier versions, under the person's name with the turn it came from)
    is not a research question."""
    by = q.get("by") or {}
    return bool(q["hypotheses"]) or not (by.get("kind") == "person" and by.get("conversation"))


def _order(out, book) -> dict:
    """The order the page shows the questions in: those the data settled, then the others, then those whose answer no
    longer holds, the latest first in each. `settled`: how many lead, which are always shown."""
    at = {q["id"]: max(q.get("at") or 0, (q.get("answer") or {}).get("at") or 0) for q in book["questions"]}

    def place(q):
        main = [r for r in q["hypotheses"] if r["role"] == "main"] or q["hypotheses"]
        return 0 if any(r["status"] in ("supported", "against") for r in main) else 2 if q["status"] == "outdated" else 1

    return {"order": [q["id"] for q in sorted(out, key=lambda q: (place(q), -at.get(q["id"], 0)))],
            "settled": sum(place(q) == 0 for q in out)}


def _leans(v) -> int:
    """1 or -1 when too few images to test all go one way, for the hypothesis or against it; else 0."""
    from plexora.intelligence.record.verdicts import leans
    from plexora.plugins.scimap.server.agentsteps import FEW_SAMPLES

    return leans(v, FEW_SAMPLES)


def _badge(q, rows, answer) -> dict | None:
    """The question's word: its hypotheses', "Not tested" while nothing answered it, none for one answered by a
    description (the answer says which step it was read from)."""
    from plexora.plugins.scimap.server import words

    if rows:
        return words.badge(words.question(rows))
    if answer and (answer.get("past") or any(s["outdated"] for s in answer["steps"])):
        return words.badge("outdated")
    return None if answer or q.get("state") == "closed" else words.badge("untested")


def _mark(rows) -> dict | None:
    """What stands beside a question's word: the mark of the main hypothesis the word is read from, where it has one."""
    from plexora.plugins.scimap.server import words

    word = words.question(rows) if rows else None
    return next((r["mark"] for r in rows if r["role"] == "main" and r.get("mark") and r["shown"] == word), None)


def _described_only(notebook_id, cell) -> bool:
    """Whether a step set groups side by side without testing them, for too few samples."""
    from plexora.plugins.scimap.server import notebooks, store

    run = notebooks._shown_run(cell) or {}  # noqa: SLF001
    return cell["tool"] in _COMPARING and bool((store.get_result(notebook_id, run.get("run_id") or "") or {}).get("described"))


def _trend(rows) -> bool:
    """Whether the best that can be said of a question's main hypotheses is a trend."""
    main = [r for r in rows if r["role"] == "main"] or rows
    return bool(main) and all(r["trend"] for r in main)


def _limits(v) -> list:
    row = v.get("row")
    if not row or v["status"] in ("running", "failed", "gone"):
        return []
    out = [f"It counts {row.get('n')} {row['unit']}{'s' if row.get('n') != 1 else ''}, not cells."]
    if _corrected(v):
        out.append(f"Corrected for the {v['family']} hypotheses of this question that were tested.")
    return out


def _state(q, rows, answer=None) -> str:
    if any(r["status"] == "outdated" for r in rows) or answer and any(s["outdated"] for s in answer["steps"]):
        return "outdated"
    if answer and answer.get("past") and not rows:  # a tested hypothesis stands on its step, whatever was said of it
        return "outdated"
    if q.get("state") == "closed":
        return "answered"
    if not rows and answer and answer["steps"] and not answer["untested"]:
        return "answered"  # asked for a description, not for a test
    main = [r for r in rows if r["role"] == "main"] or rows
    settled = [r for r in main if r["status"] in ("supported", "against") and not r["held"]]
    waiting = [r for r in rows if r["status"] in ("untested", "running", "failed", "gone")]
    return "answered" if settled and not waiting else "open"


def _nexts(notebook_id, out) -> None:
    """Each question's next move, the agenda's first for it (`agenda.moves`): the page's line under the question and
    the assistant's hint come from the one adviser. Pins and dismissals count; a question waiting on the person has
    none."""
    from plexora.intelligence.agenda import moves

    from plexora.plugins.scimap.server import agenda

    situation = {"questions": agenda.questions_of(out), **agenda._marks(notebook_id)}  # noqa: SLF001
    try:
        from plexora.plugins.scimap.server import tasks

        situation["held"] = sorted(tasks.blocked(notebook_id))
    except Exception:  # noqa: BLE001 -- without the tasks, nothing is held
        situation["held"] = []
    first = {}
    for m in moves.compute(situation)["moves"]:
        if m.get("question") and not m.get("waiting") and m["question"] not in first:
            first[m["question"]] = {k: m.get(k) for k in ("id", "kind", "title", "why", "by", "hypothesis", "objection",
                                                          "message")} | {"tier_name": moves.TIERS[m["tier"]]}
    for q in out:
        q["next"] = first.get(q["id"])


# -- the map ---------------------------------------------------------------------------------


def graph(notebook_id, shown=None, asked=None, found=None, thinking=None) -> dict:
    """The map: questions, their hypotheses, what the steps found and what to try next, as nodes and lines in four
    columns. A notebook with no question still has a map: its findings and the ideas they lead to.
    `found`: story.highlights; `thinking`: ideas.state."""
    from plexora.plugins.scimap.server import agentsteps, notebooks

    shown = shown or notebooks.view(notebook_id)
    book = asked or ledger(notebook_id, shown)
    if found is None:
        from plexora.plugins.scimap.server import story

        found = story.highlights(notebook_id, shown, findings(notebook_id, shown, book))
    from plexora.plugins.scimap.server import words as wording

    nodes, edges, used = [], [], []
    for q in book["questions"]:
        beside = q.get("mark")
        nodes.append({"id": q["id"], "column": "question", "text": q["text"], "status": q["status"],
                      "badge": {**q["badge"], "page": f"{wording.page(q['badge']['shown'], True)['page']} \u00b7 {beside['word']}",
                                "page_tone": beside["tone"]}
                      if beside and q["badge"] else q["badge"]})
        tested = {s["cell_id"] for h in q["hypotheses"] for s in h["steps"]}
        for step in (q["answer"] or {}).get("steps") or ():
            if step["cell_id"] not in tested:
                used.append(step["cell_id"])
                edges.append({"from": q["id"], "to": step["cell_id"], "kind": "about"})
        for h in q["hypotheses"]:
            mark = h.get("mark")
            nodes.append({"id": h["id"], "column": "hypothesis", "text": h["text"], "status": h["status"],
                          "word": h["page"] + (f" \u00b7 {mark['word']}" if mark else ""),
                          "tone": mark["tone"] if mark else h["page_tone"], "said": mark["text"] if mark else None})
            edges.append({"from": q["id"], "to": h["id"], "kind": "holds"})
            kind = {"supported": "supports", "against": "against"}.get(h["status"], "about")
            for step in h["steps"][-1:]:
                used.append(step["cell_id"])
                edges.append({"from": h["id"], "to": step["cell_id"], "kind": kind})
            for c in h["objections"]:
                if c["state"] == "open":
                    nodes.append({"id": c["id"], "column": "idea", "text": c["text"], "status": "open"})
                    edges.append({"from": h["id"], "to": c["id"], "kind": "open"})
            if h["status"] == "untested":
                nodes.append({"id": f"{h['id']}_t", "column": "idea", "status": "untested",
                              "text": h["expects"] or "No test chosen yet"})
                edges.append({"from": h["id"], "to": f"{h['id']}_t", "kind": "open"})
    reads = {c["id"]: [] for c in shown["notebook"]["cells"]}
    prepared = {c["id"] for c in shown["notebook"]["cells"] if c["tool"] == "prepare"}
    for source, said in (shown.get("dependents") or {}).items():
        for reader in said.get("direct") or ():
            if reader in reads and source not in prepared:
                reads[reader].append(source)
    kept = set(used)
    for cid in list(kept):  # the step a tested one was made from: what the claim rests on
        kept.update(reads.get(cid, ()))
    said = {}
    for h in found:
        said.setdefault(h["cell_id"], []).append(h)
    kept.update(said)
    # A step with no finding of its own that a claim does not stand on (the number a comparison was made from) is not
    # listed as found: its name is no finding.
    kept -= {cid for cid in kept if cid not in said and cid not in used}
    for i, c in enumerate(shown["notebook"]["cells"], 1):
        if c["id"] in kept:
            first = (said.get(c["id"]) or [None])[0]
            nodes.append({"id": c["id"], "column": "finding", "number": i, "name": agentsteps.step_name(c),
                          "text": first["title"] if first else f"{i}. {agentsteps.step_name(c)}",
                          "status": c["state"], "strength": first["strength"] if first else None,
                          "clear": first.get("clear", True) if first else True,
                          "page": wording.page_of_strength(first["strength"], first.get("clear", True)) if first else None,
                          "more": max(0, len(said.get(c["id"]) or ()) - 1),
                          "said": first["detail"] if first else agentsteps._said(notebook_id, c)})  # noqa: SLF001
            edges += [{"from": u, "to": c["id"], "kind": "made_from"} for u in reads[c["id"]] if u in kept]
    shown_ideas = 0
    for idea in (thinking or {}).get("ideas") or []:
        if idea["tested"]:
            continue  # a hypothesis by now: it stands under its question
        if idea["step"]:
            # Taken up: the finding it came from leads, through the idea, to the step it started.
            then = idea["step"]["cell_id"]
            came = [b["cell_id"] for b in idea["basis"] if b["cell_id"] in kept and b["cell_id"] != then]
            if then in kept and came:
                nodes.append({"id": idea["id"], "column": "idea", "text": idea["text"], "status": "taken",
                              "word": "Taken up"})
                edges += [{"from": c, "to": idea["id"], "kind": "led"} for c in came]
                edges.append({"from": idea["id"], "to": then, "kind": "led"})
            continue
        if shown_ideas >= MAP_IDEAS:
            continue
        shown_ideas += 1
        nodes.append({"id": idea["id"], "column": "idea", "text": idea["text"], "status": "idea",
                      "word": idea["kind_word"]})
        edges += [{"from": b["cell_id"], "to": idea["id"], "kind": "open"} for b in idea["basis"] if b["cell_id"] in kept]
    return {"nodes": nodes, "edges": edges, "layers": _layers(nodes, edges)}


#: The first layer a kind of node can stand in: the map reads left to right.
_FIRST = {"question": 0, "hypothesis": 1, "finding": 2, "idea": 3}


def _layers(nodes, edges) -> dict:
    """Each node's layer: its kind's own, or one past the furthest thing that leads to it. A finding that an idea
    led to stands to the right of the finding the idea came from, so a line of thought runs one way across the map.
    Edges that would close a loop are left out of the count: none should exist (pinned by test), and a map must
    still be drawn if one does."""
    kind = {n["id"]: n["column"] for n in nodes}
    layer = {n["id"]: _FIRST[n["column"]] for n in nodes}
    # A step made from another reads it, and stands with it, not after it: only thought moves the map on.
    forward = [(e["from"], e["to"]) for e in edges if e["kind"] != "made_from" and e["from"] in kind and e["to"] in kind]
    for _ in range(len(nodes)):
        moved = False
        for a, b in forward:
            if layer[b] <= layer[a]:
                layer[b] = layer[a] + 1
                moved = True
        if not moved:
            break
    return layer


def loops(said) -> list:
    """The nodes of a map that lead back to themselves: none, when thinking only leads on."""
    after = {}
    for e in said["edges"]:
        if e["kind"] != "made_from":
            after.setdefault(e["from"], set()).add(e["to"])
    out = []
    for start in after:
        seen, todo = set(), list(after[start])
        while todo:
            at = todo.pop()
            if at == start:
                out.append(start)
                break
            if at not in seen:
                seen.add(at)
                todo += after.get(at, ())
    return out


# -- what was found ----------------------------------------------------------------------------


def findings(notebook_id, shown=None, asked=None) -> list:
    """What the notebook's finished steps found, whoever ran them: each step's own headline, how far it carries
    (`tested` across enough samples, `trend` in too few, `described`), and the questions and hypotheses it is about."""
    from plexora.plugins.scimap.server import agentsteps, headlines, notebooks, store, story
    from plexora.plugins.scimap.server.asked import SETUP

    shown = shown or notebooks.view(notebook_id)
    asked = asked or ledger(notebook_id, shown)
    about, claims = {}, {}
    for q in asked["questions"]:
        steps = {s["cell_id"] for s in (q["answer"] or {}).get("steps") or ()}
        for h in q["hypotheses"]:
            for s in h["steps"][-1:]:
                steps.add(s["cell_id"])
                claims.setdefault(s["cell_id"], []).append({k: h[k] for k in ("id", "text", "word", "tone", "page", "page_tone", "mark", "role")})
        for s in steps:
            about.setdefault(s, []).append({"id": q["id"], "text": q["text"]})
    out = []
    document = store.load(notebook_id)
    for number, cell in enumerate(shown["notebook"]["cells"], 1):
        by = cell.get("by") or {}
        run = notebooks._shown_run(cell) or {}  # noqa: SLF001
        if cell["tool"] in SETUP or by.get("role") == "check" or cell["state"] not in ("done", "outdated") \
                or not run.get("run_id"):
            continue
        body = store.get_result(notebook_id, run["run_id"]) or {}
        head = body.get("headline")
        head = head if isinstance(head, dict) else {"strong": headlines.text(head) or "", "rest": ""}
        if not (head.get("strong") or head.get("rest")):
            continue
        unit = body.get("unit") if isinstance(body.get("unit"), dict) else {}
        contract = body.get("contract") if isinstance(body.get("contract"), dict) else {}
        few = bool(agentsteps._few(body))  # noqa: SLF001
        tested = not few and not body.get("described") and bool(
            contract.get("tested") or _tests_alone(cell["tool"])
            or (contract.get("p_read") and (contract.get("across_images") or {}).get("tested")))
        n = unit.get("n") if unit.get("unit") != "cell" else unit.get("n_images")
        name = str(unit.get("unit") if unit.get("unit") not in (None, "cell") else "image").replace("_", " ")
        # Pairs of cell types set against chance: the model, the test across the samples, and whether any pair passed.
        pairs = [r for r in body.get("pairs") or body.get("null") or () if isinstance(r, dict) and "log_ratio" in r]
        chance = None
        if tested and contract.get("chance_model"):
            # Any step set against chance inside each image and read across them (`headlines.seen_against`): pairs of
            # cell types, a zone, patches, hotspots that meet.
            across = contract.get("across_images") or {}
            chance = {"model": contract["chance_model"], "test": across.get("test"), "n": across.get("n"),
                      "unit": across.get("unit") or "image", "way": "distance" if not body.get("pairs") else "neighbors",
                      # How many stand away from chance, by what was seen: the p picks out nothing (`story._stands_out`).
                      "passing": sum(1 for r in pairs if not r.get("floored") and r.get("p_adjusted") is not None
                                     and abs(r["log_ratio"] or 0) >= story.TESTED_FLOOR) if pairs
                      else int(contract.get("chance_above") or 0),
                      **({} if pairs else {"seen": True, "line": (contract.get("chance_seen") or {}).get("line")})}
        out.append({"cell_id": cell["id"], "number": number, "name": agentsteps.step_name(cell),
                    "strong": head.get("strong") or "", "rest": head.get("rest") or "",
                    "strength": "trend" if few else "tested" if tested else "described",
                    # Tested, and nothing in it passed: a result, but not a finding to lead with.
                    **({"clear": False, "groups": [str(g.get("group") if isinstance(g, dict) else g)
                                                   for g in contract.get("groups") or ()][:2]}
                       if tested and (contract.get("passing") == 0
                                      or (chance and not chance["passing"] and not chance.get("seen"))) else {}),
                    **({"chance": chance} if chance else {}),
                    "over": f"{n} {name}{'' if n == 1 else 's'}" if n else None, "outdated": cell["state"] == "outdated",
                    "by": by.get("kind") or "person", "questions": about.get(cell["id"], []),
                    "hypotheses": claims.get(cell["id"], []), "on": _part(document, cell["id"])})
    return out


def _part(document, cell_id) -> str | None:
    """Which part of the cells a step was computed on, where that is a subset: its name and how many cells of how many."""
    from plexora.plugins.scimap.server import notebooks

    try:
        held = notebooks.data_object(document, notebooks.data_id_of(document, cell_id)) or {}
        if held.get("kind") == "main" or not held.get("name"):
            return None
        whole = (notebooks.data_object(document, None) or {}).get("n_cells")
    except Exception:  # noqa: BLE001 -- said without it
        return None
    n = held.get("n_cells")
    count = f": {n:,} of {whole:,} cells" if isinstance(n, int) and isinstance(whole, int) and whole else ""
    return f"On the subset {held['name']}{count}."


def verdict_of(notebook_id, hypothesis_id) -> dict:
    """One hypothesis as the ledger says it now."""
    for q in ledger(notebook_id)["questions"]:
        for h in q["hypotheses"]:
            if h["id"] == hypothesis_id:
                return {"hypothesis": h["id"], "question": q["id"], "status": h["status"], "word": h["word"], "reason": h["reason"],
                        "said": h["said"], "limits": h["limits"], "steps": h["steps"],
                        "next": {k: q["next"][k] for k in ("title", "why", "by")} if q["next"] else None}
    raise RunError("invalid_input", "That hypothesis is no longer in the notebook.")


def planned(notebook_id, shown=None) -> dict:
    """`{step: what the tests written down for it found}`: told before the step's own headline wherever a result is read
    again. "No difference between the groups passes" is about a screen of 109 pairs, and was read, turns later, as the
    answer to the one that was asked (live test, 2026-12-31: "the step that tests it found no difference")."""
    out: dict = {}
    for q in ledger(notebook_id, shown)["questions"]:
        for h in q["hypotheses"]:
            if h["status"] in ("supported", "against", "unsettled") and h["steps"] and not (h["test"] or {}).get("supposed"):
                out.setdefault(h["steps"][-1]["cell_id"], []).append(f"\u201c{h['text']}\u201d: {h['word']}. {h['said']}")
    return {cell: "Written down before it ran: " + " ".join(said) + " For what was not written down, the whole table: "
            for cell, said in out.items()}


def brief(notebook_id, shown=None) -> list:
    """The questions in a few lines, for the notebook's outline. A question is quoted: what somebody asked says nothing
    of the data ("P05, which image had a fold" came back as a fold in P05)."""
    out = []
    for q in ledger(notebook_id, shown)["questions"]:
        said = "; ".join(f"[{h['id']}] {h['text']} ({h['role']}): {h['word'].lower()}"
                         + (f", {h['mark']['word'].lower()}" if h.get("mark") else "") + f". {h['said']}" for h in q["hypotheses"])
        out.append(f"[{q['id']}] asked: \u201c{q['text']}\u201d ({q['status']})" + (f" -- {said}" if said else ""))
    return out


# -- the forms a person declares a test with ----------------------------------------------------


def forms(notebook_id, shown=None) -> dict:
    """What the page's test form offers: the shapes of an expectation, with this notebook's cell types, markers and
    groups to fill them. Anything else is declared by the assistant, or tested with an ordinary step."""
    from plexora.plugins.scimap.server import notebooks, store, tools

    shown = shown or notebooks.view(notebook_id)
    work = shown["working"]
    roles = shown.get("roles") or {}
    columns = {c["name"]: [str(v) for v in c.get("categories") or []] for c in work.get("columns") or []
               if c.get("kind") == "category"}
    images = work.get("image_column")
    samples = [n for n in columns if roles.get(n) == "samples" and n != images]
    groups = [{"name": n, "values": columns[n]} for n in samples if 2 <= len(columns[n]) <= 6]
    patients = [n for n in samples if len(columns[n]) > 2 and n not in {g["name"] for g in groups}]
    # The sample the notebook's own comparisons start from (`tools.replicate_for`, read off how the images nest): that
    # column first. Where each image is a sample, a column with one value for each image is the same samples under the
    # person's name for them; without one, `unit` is None. The column's name is read only where none of this is known.
    unit = {}
    try:
        document = store.load(notebook_id)
        found = tools.replicate_for(document, work, tools.column_roles(document, work))
        if found not in patients:
            rows = [r for r in tools._sample_rows(document).values() if isinstance(r, dict)]  # noqa: SLF001
            held = {n: [str(r.get(n) or "").strip() for r in rows] for n in patients}
            found = next((n for n in patients if rows and all(held[n]) and len(set(held[n])) == len(rows)), None)
        unit = {"unit": found}
        patients.sort(key=lambda n: n != found)
    except Exception:  # noqa: BLE001 -- the form still offers every column
        patients.sort(key=lambda n: not re.search(r"patient|donor|subject|case|animal|mouse", n, re.I))
    typed = [{"name": n, "values": v[:120]} for n, v in columns.items()
             if roles.get(n) in ("labels", "clusters", "neighborhoods") and len(v) >= 2]
    typed.sort(key=lambda c: roles.get(c["name"]) != "labels")
    shapes = []
    either = [EITHER, "different, either way"]    # no direction supposed: it names no group
    same = [SAME, "no difference"]
    between = [["higher", "higher in"], ["lower", "lower in"], either, same]
    if typed:
        shapes.append({"id": "neighbors", "name": "Two cell types are neighbors", "tool": "interaction", "pair": True,
                       "ways": [["more", "more than chance"], ["less", "less than chance"], either, same]})
        if groups:
            shapes += [{"id": "neighbors_between", "name": "Two cell types are neighbors more in one group",
                        "tool": "interaction", "pair": True, "between": True, "ways": between},
                       {"id": "share", "name": "A cell type takes a larger share in one group", "tool": "composition",
                        "between": True, "ways": between}]
    if groups and typed and work.get("markers"):
        shapes.append({"id": "marker", "name": "A marker is higher in one group", "tool": "expression",
                       "marker": True, "between": True, "ways": between})
    return {"shapes": shapes, "types": typed, "groups": groups, "patients": patients, **unit,
            "markers": list(work.get("markers") or [])[:400]}


def from_form(notebook_id, given) -> dict:
    """The page's filled form as a declared test."""
    shape = next((s for s in forms(notebook_id)["shapes"] if s["id"] == given.get("shape")), None)
    if shape is None:
        raise RunError("invalid_input", "Choose what would show it.")
    column = given.get("column")
    row = [given.get("a"), given.get("b")] if shape.get("pair") else [given.get("a")]
    if any(not str(r or "").strip() for r in row):
        raise RunError("invalid_input", "Choose the cell types this is about." if not shape.get("marker")
                       else "Choose the marker this is about.")
    params = {} if shape.get("marker") else {"source": column}
    test_ = {"tool": shape["tool"], "params": {k: v for k, v in params.items() if v}, "row": row,
             "expect": given.get("way"), "why": given.get("why")}
    if shape.get("between"):
        test_["between"] = {k: v for k, v in (("by", given.get("by")), ("replicate", given.get("replicate"))) if v}
        test_["group"] = None if given.get("way") in NO_WAY else given.get("group")
    return test_
