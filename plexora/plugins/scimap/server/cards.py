"""The Research page's cards: what the data has answered or shown (Findings), and what it has not (Ideas).

Nothing here decides anything. A card puts side by side what the ledger (questions.py), the steps' own results
(story.py) and the round of reading (ideas.py) already hold, in plain words about the tissue:

    said(highlight)                  one step's finding as a sentence, its size in words picked from the number (sizes.py)
    how_tested(row, tool, ...)       the one record of how a result was tested: every Test and Chance row, and the
                                     count in "Tested in 14 patients", is worded from it and from nothing else
    build(id, shown, asked, found, thinking)   `{findings, ideas, counts}` for the page
    plot(id, card)                   one value for each sample behind a card, read when its evidence is opened

One card is one result. A hypothesis and its rival read off the same row of the same step are one card, the rival
inside its evidence. A step's finding that a hypothesis is about is that hypothesis's card. The word on a card is the
page's word for the record's (`words.PAGE`); the rule that picks it is the record's, untouched.

What casts doubt on a finding is said on its card ("Check first"): what the design of the samples cannot separate,
what was noticed in what it rests on, an objection nobody dealt with, and an idea that it is an artifact.
"""

from __future__ import annotations

import functools
import logging

log = logging.getLogger("plexora.scimap.cards")

#: The order cards are read in: what holds first, what no test has looked at last.
ORDER = ("supported", "one_cohort", "weak", "mixed", "against", "not_shown", "too_little", "untested")
#: A hypothesis in one of these states has no answer from the data yet: it is a question, on the Ideas tab.
WAITING = ("untested", "running", "failed", "gone")
#: The Ideas tab's sections, in order.
SECTIONS = (("asked", "Your questions"), ("not_in", "Not in the papers read"), ("known", "Builds on earlier work"),
            ("unread", "From the findings"), ("needs", "Needs more than this data"))


def _cap(text) -> str:
    return text[:1].upper() + text[1:]


def _ends(text) -> str:
    text = str(text or "").strip()
    return text if not text or text.endswith((".", "?", "!")) else text + "."


def _many(unit, n) -> str:
    said = str(unit or "sample").replace("_", " ")
    return said if n == 1 or said.endswith("s") else f"{said}s"


# -- how a result was tested: one record, one place ----------------------------------------------------------


def _test_name(*named) -> str | None:
    """A test's name in the words every table and step says it with (`howtested.test_words`)."""
    from plexora.plugins.scimap.server import howtested

    for name in named:
        text = str(name or "").strip().split(",")[0].split(" across")[0].strip()
        key = howtested._NAMES.get(text, text)  # noqa: SLF001 -- a table says the words, a contract the name
        if text and key not in howtested.NOT_RUN:
            return howtested.test_words(key)
    return None


def how_tested(row, tool, *, judged=None, step=None, record=None) -> dict | None:
    """How one result was tested, as a record code wrote: `{test_words, test_name, unit_words, n, groups, paired_by,
    adjusted_for, p, p_adjusted, tests_in_family, family_words, effect, interval, step, tested}`.

    The only place the page's Test and Chance rows and its "Tested in N" are worded from. `row`: a tested row
    (`questions.tested_rows`); `record`: the step's own record of how it was tested (`howtested.of`), where it has
    one: the test, the unit, the count in each group, the pairing and the adjustment are then the step's, and the p
    too when the record is of this row, so the page says what the step says. `judged`: a hypothesis's verdict facts,
    where the row was declared beforehand: what the p was corrected for is then the hypotheses tested."""
    from plexora.plugins.scimap.server import headlines

    del tool
    if not row:
        return None
    judged, record = judged or {}, record or {}
    own = bool(record) and record.get("feature") == row.get("label")
    unit = record.get("unit_words") or row.get("tested_unit") or row.get("unit") or "sample"
    n = record.get("n") or row.get("n")
    of, against = row.get("of"), row.get("against")
    paired = bool(record.get("paired_by") or row.get("place") or judged.get("paired"))
    if of == "chance":
        words = headlines.chance_words(row.get("chance")) if row.get("chance") else "Against chance"
    elif paired and against:
        words = f"{_cap(str(of))} against {against} of the same {_many(unit, 2)}"
    elif against:
        words = f"{_cap(str(of))} against {against}, each {_many(unit, 1)} counted once"
    else:
        words = f"Across the {_many(unit, 2)}"
    sizes = {g["name"]: g["n"] for g in record.get("groups") or ()}
    groups = [{"name": str(g), "n": sizes.get(str(g))} for g in (of, against) if g and against]
    p, q = (record.get("p"), record.get("p_adjusted")) if own else (row.get("p"), row.get("q"))
    if of == "chance":
        # A pair set against chance inside images: on tissue with no relation between the two types that p is below
        # 0.05 nearly every time, so the page shows what was seen and no p (the step's full table keeps it).
        p = q = None
        record = {**record, "test_words": None}
        row = {**row, "test": None}
    if judged.get("whole"):
        p_adjusted, family, family_words = judged.get("q"), judged["whole"], "rows compared"
    elif judged.get("corrected"):
        p_adjusted, family, family_words = judged.get("q"), judged.get("family"), "hypotheses tested"
    elif not judged and own and q is not None and (record.get("tests_in_family") or 0) > 1:
        p_adjusted, family, family_words = q, record["tests_in_family"], "comparisons in this step"
    elif not judged and q is not None and (row.get("tests") or 0) > 1:
        p_adjusted, family, family_words = q, row["tests"], "comparisons in this step"
    else:
        p_adjusted, family, family_words = None, None, None
    return {"test_words": words, "test_name": record.get("test_words") or _test_name(row.get("test")),
            "unit_words": _many(unit, n or 2), "n": n, "groups": groups, "paired_by": unit if paired else None,
            "adjusted_for": [str(c) for c in record.get("adjusted_for") or row.get("held_equal") or judged.get("adjust") or ()],
            "p": p, "p_adjusted": p_adjusted if family else None, "tests_in_family": family, "family_words": family_words,
            "effect": row.get("effect"), "interval": [row.get("lo"), row.get("hi")], "step": step,
            "tested": (p_adjusted if p_adjusted is not None else p) is not None}


def _counted(how) -> str | None:
    """"6 and 5 patients" for two groups, "9 patients" for the same patients twice or where a group's count is not
    known."""
    sizes = [g["n"] for g in how["groups"]]
    if how["paired_by"] or len(sizes) != 2 or None in sizes:
        return f"{how['n']} {how['unit_words']}" if how["n"] else None
    return f"{sizes[0]} and {sizes[1]} {how['unit_words']}"


def _tested_in(how, word=None) -> str | None:
    """"Tested in 14 patients"; where no test ran, "Seen in 4 images"; a paired result is "9 patients, each compared
    with itself", never 9 vs 9."""
    if not how or not how.get("n"):
        return None
    tested = how["tested"] and word != "too_little"
    return f"{'Tested' if tested else 'Seen'} in {how['n']} {how['unit_words']}" + (
        ", each compared with itself" if tested and how["paired_by"] else "")


def _rows(row, tool, how, steps=()) -> list:
    """The rows under Evidence: what was found with its number, then Test and Chance from the one record, then the
    step."""
    from plexora.plugins.scimap.server import sizes
    from plexora.plugins.scimap.server.headlines import p_text

    out = []
    if row:
        size = sizes.of_row(row, sizes.kind_of(tool, row, {"effect": row.get("measure")}))
        of, against = row.get("of"), row.get("against")
        if size:
            where = (" than chance" if size["link"] == "than" else " as chance") if of == "chance" else \
                "" if of == "risk" or not of else f" in {of}" + (f" {size['link']} in {against}" if against else "")
            out.append({"label": "Result", "text": f"{_cap(size['words'])}{where}" + (f" ({size['number']})" if size["number"] else "")})
        elif row.get("size"):
            out.append({"label": "Result", "text": _cap(str(row["size"]))})
    if how:
        test = how["test_words"] + (", with " + " and ".join(how["adjusted_for"]) + " held equal" if how["adjusted_for"] else "")
        counted = _counted(how)
        out.append({"label": "Test", "text": test + (f" ({how['test_name']})" if how["test_name"] else "")
                    + (f", {counted}" if counted else "")})
        p = how["p_adjusted"] if how["p_adjusted"] is not None else how["p"]
        if p is not None:
            out.append({"label": "Chance", "text": f"p {p_text(p)}" + (
                f", allowing for the {how['tests_in_family']} {how['family_words']}" if how["tests_in_family"] else "")})
    if steps:
        out.append({"label": "From", "steps": [dict(s) for s in steps]})
    return out


# -- a finding in a sentence -------------------------------------------------------------------


def _between(row, tool, about=None) -> str | None:
    """One thing against another group, its size in words: "AT1 cells are about as common in placebo as in active"."""
    from plexora.plugins.scimap.server import sizes, story

    of, against = row.get("of"), row.get("against")
    if not of or not against or of in ("chance", "risk") or " next to " in str(row.get("label")):
        return None
    kind = sizes.kind_of(tool, row, {"effect": row.get("measure")})
    size = sizes.of_row(row, kind)
    if size is None:
        return None
    name = story._tidy(row["label"])  # noqa: SLF001
    if kind == "common" and (about or story.typed(name)):
        subject = f"{_cap(story._cells(about or name))} are"  # noqa: SLF001
    else:
        subject = f"{_cap(name)} is"
    return f"{subject} {size['words']} in {of} {size['link']} in {against}"


def _of_row(row, tool) -> str | None:
    """A tested row as a sentence about the tissue, or None where code has no plain reading of it."""
    from plexora.plugins.scimap.server import story

    names = row.get("names")
    try:
        if names and len(names) == 2 and row.get("of") == "chance" and all(story.typed(n) for n in names):
            if row.get("way") == "distance" or tool == "distance":
                return story._nearest({**row, "agree": row.get("agree") or [0, 0]}, "image")["title"]  # noqa: SLF001
            return story._pair(row, str(row.get("unit") or "image"))["title"]  # noqa: SLF001
        return _between(row, tool)
    except (KeyError, TypeError, ValueError):
        return None


def _agreed(row) -> str | None:
    """"This was true in 13 of 14 images", where a row says in how many it went its way."""
    above, of = row.get("agree") or (None, None)
    if not of or of < 2 or above is None or row.get("effect") is None:
        return None
    with_it = above if (row["effect"] > 0) != (row.get("way") == "distance") else of - above
    unit = _many(row.get("unit") or "image", of)
    return f"This was true in all {of} {unit}." if with_it == of else f"This was true in {with_it} of {of} {unit}."


def _one_study(row) -> str:
    """The limit of a result tested in one notebook's patients, which the page's word alone no longer says."""
    agreed = _agreed(row) if row else None
    return f"{agreed[:-1]}; not yet repeated in another study." if agreed else _MEANS["one_cohort"]


def _missed(row) -> str:
    n = (row or {}).get("smallest")
    if isinstance(n, (int, float)) and n >= 1 and row.get("against"):
        return f"With {int(n)} {_many(row.get('unit'), n)} in the smaller group, a small difference could be missed."
    return "A small difference could be missed."


#: One sentence on what a word means here, or its limit. No figure in any of them.
_MEANS = {
    "supported": "It holds in patients from more than one cohort.",
    "one_cohort": "Tested in this study only, not yet repeated in another.",
    "weak": "It points that way, but not enough to be sure.",
    "mixed": "Results disagree between parts of the samples.",
    "against": "A test that could have shown it went the other way.",
    "not_shown": "A small difference could be missed.",
    "too_little": "Too few samples to test it.",
    "untested": "Seen in the data, with no test behind it yet.",
}


def said(h) -> dict:
    """A step's finding (a highlight of story.py) as the page says it: `{title, sentence, built}`. `built`: the title
    was put together here from what was measured, so nobody's rewording replaces it."""
    row = h.get("row") or {}
    built = _between(row, h["tool"], (h.get("groups") or {}).get("about")) if row and h.get("groups") else None
    title = built or h["title"]
    head, colon, tail = title.partition(": ")
    if colon and tail[:1].isdigit():
        title = head  # the figure a headline ends on is in the step, not in the sentence
    strength, clear = h["strength"], h.get("clear", True)
    agreed = _agreed(row) if row else None
    if strength == "tested" and not clear:
        sentence = _missed(row)
    elif strength == "trend":
        sentence = agreed[:-1] + ", too few to test." if agreed else "Every sample goes the same way, but there are too few to test."
    elif strength == "tested":
        sentence = _one_study(row)
    else:
        sentence = _MEANS["untested"]
    return {"title": _ends(title), "sentence": sentence, "built": bool(built)}


# -- what to check first ---------------------------------------------------------------------------


def _checks_of(h) -> list:
    """What casts doubt on a hypothesis's result, as the record holds it: each a fact or somebody's objection."""
    judged = h.get("judged") or {}
    out = []
    if h.get("mark"):
        out.append({"text": h["mark"]["text"], "fact": True})
    out += [{"text": o["text"], "objection": o["id"]} for o in h.get("objections") or () if o.get("state") == "open"]
    if judged.get("short"):
        out.append({"text": judged["short"][1], "fact": True})
    for key in ("shared", "turns"):
        if judged.get(key):
            out.append({"text": judged[key], "fact": True})
    return out


def _fact(checks) -> bool:
    """Whether code found one of these in the data or the design of the samples (a batch that matches the groups, a
    patient in two groups, images counted where nothing says whose they are). The page never shows its solid word
    above one: a doubt somebody thought of (an objection, an idea) lowers nothing."""
    return any(c.get("fact") for c in checks)


def _by_chance(row) -> list | None:
    """`questions._by_chance_alone`: why a pair set against shuffled labels settles nothing, `[kind, sentence]`."""
    from plexora.plugins.scimap.server import questions

    return questions._by_chance_alone(row) if row else None  # noqa: SLF001


def _doubts(checks, cells, finding=None) -> list:
    """The ideas that a finding is an artifact or a bias (`ideas.state`: `checks`), for a card that stands on `cells`
    and says the finding `finding`. One that names its findings (`about`) stands beside those only: a step can hold
    several, and a doubt about one is not a doubt about the others."""
    return [{"text": c["text"], "idea": c["id"], "test": bool(c.get("test"))} for c in checks
            if (finding in c["about"] if c.get("about") else {b["cell_id"] for b in c.get("basis") or ()} & set(cells))]


def _unique(checks) -> list:
    seen, out = set(), []
    for c in checks:
        key = " ".join(str(c["text"]).casefold().split())
        if key and key not in seen:
            seen.add(key)
            out.append({**c, "text": _ends(c["text"])})
    return out


# -- the cards ------------------------------------------------------------------------------------------


def _waits(h) -> bool:
    """Whether the data has said nothing of a hypothesis yet."""
    return h["status"] in WAITING and not h.get("judged")


def _claim_card(q, group, checks, lead_of_question, earlier, titles, by_row, behind) -> dict:
    """One result that hypotheses were written down for: the main one leads, the others are inside its evidence."""
    from plexora.plugins.scimap.server import words

    h = next((x for x in group if x["role"] == "main"), group[0])
    judged = h.get("judged") or {}
    row, tool = judged.get("row") or {}, judged.get("tool")
    shown = h["shown"] if h["shown"] in ORDER else "untested"
    step = h["steps"][-1] if h["steps"] else None
    found = by_row.get((step["cell_id"] if step else None, row.get("label")))
    of_step = behind(step["cell_id"], row.get("label")) if step and row else {}
    how = how_tested(row, tool, judged={**judged, "paired": bool((h.get("test") or {}).get("than")),
                                        "adjust": ((h.get("test") or {}).get("between") or {}).get("adjust")}, step=step,
                     record=of_step.get("record"))
    by_chance = (judged.get("short") or [None])[0] in ("chance", "chance_alone")
    seen_first = h["status"] == "seen_first" or bool((h.get("test") or {}).get("seen_in"))
    title = h["text"]
    if shown in ("not_shown", "against") and row:
        # What was found, not what was supposed: the supposition is inside the evidence, with its word.
        title = _of_row(row, tool) or (titles.get(found["id"]) if found else None) or h["text"]
    if h["status"] == "outdated":
        sentence = "A step it rests on changed. Test it again."
    elif seen_first:
        sentence = "It was seen before a test was written down, so these samples cannot confirm it."
    elif shown == "against" and judged.get("same"):
        sentence = "It supposed no difference, and a test found one."
    elif by_chance:
        sentence = judged["short"][1]
    elif shown == "not_shown":
        sentence = _missed(row)
    elif shown == "one_cohort":
        sentence = _one_study(row)
    elif shown == "weak" and h.get("held"):
        sentence = "The test holds, but a doubt about it is still open."
    elif shown == "too_little" and row.get("unit"):
        sentence = f"Too few {_many(row['unit'], 2)} to test it."
    else:
        sentence = _MEANS[shown]
    cells = [s["cell_id"] for s in h["steps"]]
    marks = []
    if h["status"] == "outdated":
        marks.append({"word": "Out of date", "tone": "warn", "tip": "A step it rests on changed since it was tested"})
    if seen_first:
        marks.append({"word": "Seen first", "tone": "plain", "tip": "Chosen after its result was on the page"})
    mine = _unique([*(c for x in group for c in _checks_of(x)),
                    *({"text": t, "fact": True} for t in of_step.get("facts") or ()),
                    *_doubts(checks, cells, found["id"] if found else None)])
    return {
        "id": f"h:{h['id']}", "kind": "claim", "shown": shown, **words.page(shown, bool(h.get("mark")) or _fact(mine)),
        "marks": marks,
        "tested": None if h["status"] == "outdated" else _tested_in(how, shown),
        "title": _ends(title), "sentence": sentence,
        # What the sentence already says is not said again under it.
        "checks": [c for c in mine if c["text"] != _ends(sentence)],
        "earlier": earlier.get(found["id"]) if found else None,
        "action": {"do": "test", "label": "Test again", "hypothesis": h["id"]} if h["status"] == "outdated" else {"do": "evidence"},
        "hypothesis": h["id"], "question": q["id"], "cell_id": cells[-1] if cells else None,
        "evidence": {
            "rows": _rows(row, tool, how, h["steps"][-1:]),
            "plot": bool(row and (row.get("against") or (h.get("test") or {}).get("than"))),
            # Every hypothesis read off this result, with the word each carries: the rival is here, not on a card.
            "claims": [{"id": x["id"], "text": x["text"], "role": x["role"], "page": x["page"], "page_tone": x["page_tone"],
                        "tip": x.get("tip")} for x in sorted(group, key=lambda x: x["id"] != h["id"])],
            "limits": [line for line in h.get("limits") or () if "not cells" not in line and "Corrected for" not in line],
            "answer": q.get("answer") if lead_of_question else None,
            "question": {"id": q["id"], "text": q["text"], "state": q.get("state")}}}


def _step_card(h, checks, earlier, titles, behind) -> dict:
    """What a step found with no hypothesis written down for it."""
    from plexora.plugins.scimap.server import words

    mine = said(h)
    word = words.page_of_strength(h["strength"], h.get("clear", True))
    row = h.get("row") or {}
    step = {"cell_id": h["cell_id"], "number": h["number"], "name": h["step"]}
    tested = h["strength"] == "tested"
    of_step = behind(h["cell_id"], row.get("label")) if tested and row else {}
    chance = h.get("chance") or {}
    # A step of pairs against chance with no one pair to lead says its chance model and its test all the same.
    tested_as = row or ({"of": "chance", "chance": chance["model"], "test": chance.get("test"), "n": chance.get("n"),
                         "tested_unit": chance.get("unit")} if chance else {})
    how = how_tested(tested_as, h["tool"], step=step, record=of_step.get("record")) if tested else None
    sentence = mine["sentence"]
    held = None
    if tested and h.get("clear", True):
        from plexora.plugins.scimap.server import headlines

        held = _by_chance(row) or (["chance", headlines.chance_said(chance["model"])] if not row and chance.get("model") else None)
    if held:
        # Against shuffled labels a pair settles nothing (the hypotheses' rule, `questions._by_chance_alone`): together
        # leans, apart shows nothing.
        shown = "weak" if held[0] == "chance" else "not_shown"
        word, sentence = {"shown": shown, **words.page(shown), "tip": held[1]}, held[1]
    facts = [*([h["caution"]] if h.get("caution") else []), *(of_step.get("facts") or ())]
    doubts = _unique([*({"text": t, "fact": True} for t in facts), *_doubts(checks, [h["cell_id"]], h["id"])])
    if _fact(doubts):
        word = {**word, **words.page(word["shown"], True)}
    # Set against chance inside images: what was seen, whatever the test across them gave.
    inside = bool(chance) or row.get("of") == "chance"
    over = f"{'Tested' if tested and not inside else 'Seen'} in {h['over']}" if h.get("over") and h["strength"] != "described" else None
    return {
        "id": f"f:{h['id']}", "kind": "step", **word,
        "marks": [{"word": "Out of date", "tone": "warn", "tip": "A step it rests on changed since it ran"}] if h.get("outdated") else [],
        "tested": (_tested_in(how) if row else None) or over,
        # A title says what was measured: a rewording stands in only where the step's own line reads like an analysis.
        "title": mine["title"] if mine["built"] else titles.get(h["id"]) or mine["title"], "sentence": sentence,
        "checks": doubts,
        "earlier": earlier.get(h["id"]),
        "action": {"do": "ask", "label": "Test this", "step": step} if h["strength"] == "described" else {"do": "evidence"},
        "hypothesis": None, "question": None, "cell_id": h["cell_id"],
        "evidence": {"rows": _rows(row, h["tool"], how, [step]), "plot": bool(row and row.get("against")) and h["strength"] != "described",
                     "claims": [], "limits": [], "answer": None, "question": None}}


def _answer_card(q) -> dict:
    """A question answered from a description, with no hypothesis: the answer's first sentence, the rest inside."""
    from plexora.plugins.scimap.server import words

    answer = q["answer"]
    first = str(answer["text"]).split("\n\n")[0]
    cut = first.find(". ")
    past = q.get("status") == "outdated"
    return {
        "id": f"q:{q['id']}", "kind": "answer", "shown": "untested", **words.page("untested"),
        "marks": [{"word": "Out of date", "tone": "warn", "tip": answer.get("past") or "A step it was read from changed"}] if past else [],
        "tested": None, "title": _ends(q["text"]), "sentence": first[:cut + 1] if cut > 0 else first,
        "checks": [], "earlier": None, "action": {"do": "evidence"}, "hypothesis": None, "question": q["id"],
        "cell_id": (answer["steps"] or [{}])[-1].get("cell_id"),
        "evidence": {"rows": _rows(None, None, None, answer["steps"]), "plot": False, "claims": [], "limits": [],
                     "answer": answer, "question": {"id": q["id"], "text": q["text"], "state": q.get("state")}}}


def _asked_cards(q) -> list:
    """A question's hypotheses the data has not answered, or the question itself when it has none."""
    from plexora.plugins.scimap.server import words

    menu = {"id": q["id"], "text": q["text"], "state": q.get("state")}
    if not q["hypotheses"]:
        if q.get("answer"):
            return []
        closed = q.get("state") == "closed"
        return [{"id": f"q:{q['id']}", "kind": "question", "shown": "untested",
                 **(words.page("untested") if not closed else {"page": "Answered", "page_tone": "plain", "tip": "Marked as answered"}),
                 "title": q["text"], "sentence": None, "expects": None,
                 "action": None if closed else {"do": "frame", "label": "Test this", "question": q["id"]},
                 "hypothesis": None, "question": menu}]
    out = []
    for h in q["hypotheses"]:
        if not _waits(h):
            continue
        state = h["status"] if h["status"] in ("running", "failed", "gone") else None
        word = {"page": words.SHOWN[state][0], "page_tone": words.SHOWN[state][1], "tip": None} if state \
            else {"page": "Rejected", "page_tone": "plain", "tip": words.MEANS["rejected"]} if h["shown"] == "rejected" \
            else words.page("untested")
        ready = bool(h.get("test")) and h["status"] == "untested"
        out.append({"id": f"h:{h['id']}", "kind": "hypothesis", "shown": h["shown"], **word,
                    "title": h["text"], "sentence": h["said"] if state in ("failed", "gone") else None,
                    "expects": h.get("expects"),
                    "action": None if h["shown"] == "rejected" or state == "running" else
                    {"do": "test", "label": "Test this", "hypothesis": h["id"]} if ready else
                    {"do": "declare", "label": "Test this", "hypothesis": h["id"]},
                    "hypothesis": h["id"], "question": menu})
    return out


def _idea_card(i) -> dict:
    told = i.get("earlier")
    section = "needs" if not i.get("test") and i.get("needs") else "unread" if not told else \
        "not_in" if told["label"] == "not_in" else "known"
    return {"id": i["id"], "kind": "idea", "section": section, "earlier": told,
            "needs": i.get("needs") if section == "needs" else None,
            "title": i.get("question") or i["text"], "text": i["text"], "sentence": i.get("why"), "if_so": i.get("shows"),
            "basis": i.get("basis") or [], "test": i.get("test"), "by": i.get("by")}


def behind(notebook_id, shown=None):
    """What a card reads from the step it stands on: `(cell_id, label) -> {record, facts}`.

    `record`: the step's own record of how it was tested (`howtested.of`), of the row named `label` where the step's
    table holds it. `facts`: what code found in the design of the samples behind that test, each a sentence: the images
    of a group share a patient or a block nobody named, or each image was counted where nothing says whose it is."""
    from plexora.plugins.scimap.server import agentsteps, howtested, notebooks, questions, store, story

    shown = shown or notebooks.view(notebook_id)
    cells = {c["id"]: (n, c) for n, c in enumerate(shown["notebook"]["cells"], 1)}
    kept: dict = {}

    def step(cell_id):
        if cell_id not in kept:
            number, cell = cells.get(cell_id) or (None, None)
            run = notebooks._shown_run(cell) or {} if cell else {}  # noqa: SLF001
            body = (store.get_result(notebook_id, run["run_id"]) if run.get("run_id") else None) or {}
            kept[cell_id] = (number, cell, run.get("effective") or {}, body)
        return kept[cell_id]

    def read(cell_id, label=None) -> dict:
        try:
            number, cell, effective, body = step(cell_id)
            if not body:
                return {}
            facts = []
            if cell["tool"] in story.COMPARES:
                unit = body.get("unit") if isinstance(body.get("unit"), dict) else {}
                # The column the groups are of: Compare groups' own, Association's outcome, Survival's groups.
                from plexora.plugins.scimap.server import tools

                given = effective.get("inputs") or {}
                told = questions.shared_by(notebook_id, given.get(tools._COMPARED_BY.get(cell["tool"], "by")) or given.get("by"),  # noqa: SLF001
                                           {"unit": unit.get("unit"), "against": True})
                guessed = agentsteps.images_as_samples(store.load(notebook_id), body)
                facts = [t for t in (told, guessed) if t]
            return {"record": howtested.of(body, effective, number, feature=label), "facts": facts}
        except Exception:  # noqa: BLE001 -- a card stands on its row without them
            log.info("nothing read behind %s of %s", cell_id, notebook_id, exc_info=True)
            return {}

    return read


def _same_result(h) -> tuple | None:
    """What makes a Compare groups step's finding and an Association's the same test: the same row between the same
    groups on the same cells, with the same test, p, corrected p and count. None for any other step, and for one that
    is out of date."""
    row = h.get("row") or {}
    if h["strength"] != "tested" or h["tool"] not in ("compare", "association") or h.get("outdated") or row.get("p") is None:
        return None
    return tuple(row.get(k) for k in ("label", "of", "against", "p", "q", "n", "test")) + (row["effect"] > 0, h.get("on"))


def _add_step(card, other) -> None:
    """A second step that found what `card` says: named beside the first in the evidence, its doubts kept."""
    rows = {r["label"]: r for r in card["evidence"]["rows"]}
    more = [s for r in other["evidence"]["rows"] if r["label"] == "From" for s in r["steps"]]
    if "From" in rows:
        rows["From"]["steps"] += [s for s in more if s not in rows["From"]["steps"]]
    card["checks"] = _unique([*card["checks"], *other["checks"]])
    card["earlier"] = card["earlier"] or other["earlier"]


def build(asked, found, thinking, behind=None) -> dict:
    """`{findings, ideas: {sections}, counts}`. `asked`: the ledger; `found`: story.highlights, in the order they
    lead; `thinking`: ideas.state; `behind`: what each card's step holds (`behind(notebook_id)`)."""
    thinking = thinking or {}
    behind = behind or (lambda cell_id, label=None: {})
    checks, earlier, titles = thinking.get("checks") or [], thinking.get("earlier") or {}, thinking.get("titles") or {}
    by_row = {(h["cell_id"], (h.get("row") or {}).get("label")): h for h in found if h.get("row")}
    cards, questions, claimed = [], [], set()
    by_id = {q["id"]: q for q in asked["questions"]}
    for q in [by_id[i] for i in asked.get("order") or list(by_id) if i in by_id]:
        groups: dict = {}
        for h in q["hypotheses"]:
            if _waits(h):
                continue
            cell = h["steps"][-1]["cell_id"] if h["steps"] else None
            label = ((h.get("judged") or {}).get("row") or {}).get("label")
            groups.setdefault((cell, label) if label else (h["id"],), []).append(h)
            claimed.add((cell, label))
        for n, group in enumerate(groups.values()):
            cards.append(_claim_card(q, group, checks, n == 0, earlier, titles, by_row, behind))
        if not q["hypotheses"] and q.get("answer"):
            cards.append(_answer_card(q))
        questions += _asked_cards(q)
    once: dict = {}
    settled = {h["id"] for q in asked["questions"] for h in q["hypotheses"] if not _waits(h)}
    for h in found:
        mine = [c for c in h.get("hypotheses") or () if c["id"] in settled]
        row = h.get("row")
        # A step's finding that a hypothesis is about is that hypothesis's card: the same result is not said twice.
        if (row and (h["cell_id"], row.get("label")) in claimed) or (mine and not row):
            continue
        card = _step_card(h, checks, earlier, titles, behind)
        # Compare groups and Association on the same groups find the same thing: one card, from both steps.
        key = _same_result(h)
        first = once.setdefault(key, {h["tool"]: card}) if key else {h["tool"]: card}
        if h["tool"] not in first and all(c["shown"] == card["shown"] for c in first.values()):
            _add_step(next(iter(first.values())), card)
            first[h["tool"]] = card
            continue
        cards.append(card)
    cards.sort(key=lambda c: (bool(c["marks"]) and c["marks"][0]["word"] == "Out of date", ORDER.index(c["shown"])))
    ideas = [_idea_card(i) for i in thinking.get("ideas") or () if not i.get("tested") and not i.get("step")]
    sections = [{"id": "asked", "title": dict(SECTIONS)["asked"], "cards": questions}] + [
        {"id": key, "title": title, "cards": [i for i in ideas if i["section"] == key]} for key, title in SECTIONS[1:]]
    sections = [s for s in sections if s["cards"]]
    return {"findings": cards, "ideas": {"sections": sections},
            "counts": {"findings": len(cards), "ideas": sum(len(s["cards"]) for s in sections)}}


# -- one value for each sample -----------------------------------------------------------------------------


def plot(notebook_id, card_id) -> dict | None:
    """The values behind a card, one for each sample: `{label, unit, groups: [{name, values}], paired}`. `paired`: the
    two values of each sample belong together (`groups[0].values[i]` with `groups[1].values[i]`). None where the
    step keeps no value for each sample. Never raises."""
    try:
        return _plot(notebook_id, str(card_id or ""))
    except Exception:  # noqa: BLE001 -- the evidence stands without its picture
        log.info("no plot for %s of %s", card_id, notebook_id, exc_info=True)
        return None


def _plot(notebook_id, card_id):
    from plexora.plugins.scimap.server import notebooks, questions, story

    shown = notebooks.view(notebook_id)
    cells = {c["id"]: c for c in shown["notebook"]["cells"]}
    kind, _, rest = card_id.partition(":")
    if kind == "h":
        held = questions.load(notebook_id)["hypotheses"].get(rest) or {}
        declared, ran = held.get("test") or {}, held.get("ran") or {}
        asked = questions.ledger(notebook_id, shown)
        h = next((x for q in asked["questions"] for x in q["hypotheses"] if x["id"] == rest), None)
        row = ((h or {}).get("judged") or {}).get("row")
        if not row:
            return None
        if declared.get("than"):
            return _paired(notebook_id, ran.get("cell"), tuple(declared["row"]), tuple(declared["than"]))
        cell = cells.get(ran.get("answer"))
        return _by_group(notebook_id, cell, row["label"]) if cell else None
    if kind == "f":
        h = next((x for x in story.highlights(notebook_id, shown) if x["id"] == rest), None)
        cell = cells.get((h or {}).get("cell_id"))
        row = (h or {}).get("row")
        return _by_group(notebook_id, cell, row["label"]) if cell and row else None
    return None


def _by_group(notebook_id, cell, label) -> dict | None:
    from plexora.plugins.scimap.server import notebooks

    run = notebooks._shown_run(cell) or {}  # noqa: SLF001
    if cell.get("tool") != "compare" or not run.get("run_id"):
        return None
    return _read_groups(notebook_id, cell["id"], run["run_id"], str(label))


@functools.lru_cache(maxsize=128)
def _read_groups(notebook_id, cell_id, run_id, label):
    """Kept by the run it was read from."""
    import math

    from plexora.plugins.scimap.server import headlines, notebooks, resultpairs, results, store, strata, tools, working

    del run_id
    document = store.load(notebook_id)
    cell = next(c for c in document["cells"] if c["id"] == cell_id)
    effective = (notebooks._shown_run(cell) or {}).get("effective") or {}  # noqa: SLF001
    work = notebooks.work_for(document, cell_id)
    name = effective.get("label")
    with working.read_turn(work["path"]):
        try:
            params = results._uns_dict(work["path"], f"{name}_params")  # noqa: SLF001
            frame = results._samples_frame(work["path"], name)  # noqa: SLF001
        except KeyError:
            return None
    groups = [str(g) for g in (params.get("groups") if params.get("groups") is not None else ())]
    by = str(params.get("groupBy") or "")
    if not by or not 2 <= len(groups) <= 6 or params.get("strataBy"):
        return None
    pairs = results._result_pairs(effective, work) if params.get("what") == "result" else None  # noqa: SLF001

    def named(column):
        text = resultpairs.name(column, pairs) if pairs else str(column)
        return headlines.without_place(text, params).replace("/", "|")

    here = [c for c in frame.columns if str(c) != "nCells" and named(c) == label.replace("/", "|")]
    if len(here) != 1:
        return None
    unit = str(params.get("replicateBy") or "")
    pair = str(params.get("pairBy") or "")
    if pair and unit == f"{pair}::{by}" and len(groups) == 2:
        # The same patients in both groups: a sample is "patient::group", and the two values of a patient are joined.
        held: dict = {}
        for sample, value in frame[here[0]].items():
            who, _, group = str(sample).rpartition("::")
            if group in groups and isinstance(value, (int, float)) and math.isfinite(value):
                held.setdefault(who, {})[group] = round(float(value), 4)
        both = [v for v in held.values() if len(v) == 2]
        if len(both) < 2:
            return None
        return {"label": label, "unit": pair.replace("_", " "), "paired": True,
                "groups": [{"name": g, "values": [v[g] for v in both]} for g in groups]}
    unit = None if unit == str(work.get("image_column") or "imageid") else unit
    samples = strata.per_unit(tools._sample_rows(document), unit)  # noqa: SLF001
    out = {g: [] for g in groups}
    for sample, value in frame[here[0]].items():
        group = str((samples.get(str(sample)) or {}).get(by))
        if group in out and isinstance(value, (int, float)) and math.isfinite(value):
            out[group].append(round(float(value), 4))
    if sum(bool(v) for v in out.values()) < 2:
        return None
    return {"label": label, "unit": (unit or "image").replace("_", " "), "paired": False,
            "groups": [{"name": g, "values": out[g]} for g in groups]}


def _paired(notebook_id, cell_id, names, than) -> dict | None:
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import store, withinimage

    if not cell_id:
        return None
    first, second, _tool, _chance, labels, _pairs = withinimage._values(notebook_id, cell_id, list(names), list(than))  # noqa: SLF001
    both = pd.DataFrame({"a": first, "b": second}).replace([np.inf, -np.inf], np.nan).dropna()
    unit, patients = withinimage._units(store.load(notebook_id), cell_id)  # noqa: SLF001
    if patients:
        who = dict(patients)
        both = both.groupby([who.get(i, i) for i in both.index]).mean()
    if len(both) < 2:
        return None
    return {"label": "", "unit": str(unit).replace("_", " "), "paired": True,
            "groups": [{"name": labels[0], "values": [round(float(v), 4) for v in both["a"]]},
                       {"name": labels[1], "values": [round(float(v), 4) for v in both["b"]]}]}
