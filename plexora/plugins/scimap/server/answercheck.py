"""An answer held against the steps it cites, by code, after it is written.

    check(notebook_id, text)   `{"sentences": [{text, kind, steps}], "doubts": [{text, rule, why}]}`

Each sentence is one of the kinds the page tells apart:

    observed   read off a step's result
    tested     a step that tested it across samples says so
    reading    what the writer makes of a result ("this suggests")
    assumed    taken for granted, by a person or the assistant
    known      from outside this data, with its source where one was looked up

and None for a sentence that states nothing (a next step, a question). Four things are doubted:

    number      a number no step holds, or that is in another step than the one cited
    comparison  groups of samples compared on a step that did not test between samples
    statistic   significance claimed on a step with no test, or with too few samples for one
    cause       a cause stated as a result

A doubt is worded for whoever wrote the sentence: the assistant is told before its next message
(`assistant._catch_up`). The rules for numbers and words are SCIMAP Pro's (`ai/_mcp/_claims.py`), read here from a
notebook's steps instead of a session's runs. When in doubt about the doubt, nothing is said: a wrong alarm costs
more trust than a missed one. An answer that states its own limit ("each stage is one patient") has said what the
comparison rule would.
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger("plexora.scimap.answercheck")

KINDS = ("observed", "tested", "reading", "assumed", "known")
_CITE = re.compile(r"\s*\[steps? [\d,\s\u2013and-]+\]", re.I)
_SOURCE = re.compile(r"\[?\bsrc_\w+\]?")
_READING = re.compile(r"\b(suggest\w*|may|might|could|likely|unlikely|probabl[ey]|possibl[ey]|perhaps|"
                      r"consistent with|appears?|seems?|points? to|hints?|trend\w*|would mean|I read)\b", re.I)
_KNOWN = re.compile(r"\b(is known|are known|well known|known to|previous(?:ly)? (?:stud|report)\w*|published|"
                    r"in the literature|studies (?:show|report|have)|has been reported)\b", re.I)
_ASSUMED = re.compile(r"\b(assum\w+|I (?:took|treated|counted|used) .{1,60} as|taken as|treated as|counted as one)\b",
                      re.I)
_NEXT = re.compile(r"\b(would (?:settle|show|tell|need|help|answer)|next step|to settle|worth (?:testing|checking)|"
                   r"should be)\b", re.I)
#: The writer's own limit on a claim about groups.
_LIMIT = re.compile(r"\b(too few|only (?:one|two|\d+) \w+|(?:one|single|a single) (?:patient|image|sample|donor|mouse)|"
                    r"trend|not tested|no test|cannot (?:tell|say|be)|can't (?:tell|say|be)|not significant|describes? (?:these|only)|"
                    r"may be that patient|by chance alone)\b", re.I)
_ROUGH = re.compile(r"(?:\b(?:about|around|roughly|nearly|almost|approximately|some|close to)|[~\u2248])\s*$", re.I)
_BOUND = re.compile(r"\b(?:under|over|below|above|at least|at most|up to|more than|less than|fewer than|greater than)\s*$", re.I)
#: What makes a number a ratio the writer may have worked out: "4 times", "40% fewer".
_RATIO = re.compile(r"^\s*(?:times\b|-?fold\b|x\b|\u00d7|(?:%|percent)\s+(?:\w+\s+)?(?:lower|higher|fewer|more|less|smaller|"
                    r"larger|rarer|drop|fall|rise|increase|decrease|reduction))", re.I)
_LEVEL = re.compile(r"mean|median|average|%|share|cells|count|distance|density", re.I)
#: Words that compare, beside SCIMAP Pro's own, and the ones there that name a group instead.
_COMPARES = {"fewer", "rarer", "commoner", "larger", "smaller", "closer", "farther", "than", "against", "twice", "half",
             "times", "rare", "gone", "absent"}
_LOG = re.compile(r"log", re.I)
#: A name with a number in it is no measurement: Ki-67, PD-L1, IL-17A, CD8.
_NAME = re.compile(r"\b[A-Za-z][A-Za-z]*[-\u2011 ]?(?:alpha|beta)?-\d+\w*|\b[A-Za-z]+\d+\w*")
_CONFIDENCE = re.compile(r"\b9\d(?:\.\d+)?\s*% (?:confidence|interval|CI)\b", re.I)
#: Rows and columns looked at for a ratio the writer worked out ("4 times"), and numbers read from one step.
_RATIO_CELLS, _MOST = 40, 60_000
#: Lists longer than this are per cell: nobody quotes them one by one, and they would match any number.
_PER_CELL = 1_000
#: Parts of a result that hold no finding, the ones read whatever their size, and the size above which another is a grid.
_NOT_READ = ("x", "y", "codes", "values", "stamps", "run_id", "v")
_READ = ("headline", "table", "tables", "pairs", "groups", "notes", "unit", "contract")
_GRID = 400


def sentences(text) -> list:
    """An answer in sentences, each with the citation that follows it."""
    out = []
    for block in re.split(r"\n+", str(text or "")):
        block = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", "", block).replace("**", "").strip()
        if not block or block.startswith(("|", "#", "```")):
            continue
        parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\[\"\u201c(])", block)
        held = []
        for part in parts:
            only_cites = not _SOURCE.sub("", _CITE.sub("", part)).strip(" .[],;")
            short = held and re.search(r"\b(?:e\.g|i\.e|vs|al|ca|approx|Fig|no)\.$", held[-1])
            if held and (only_cites or short):
                held[-1] = f"{held[-1]} {part}"
            else:
                held.append(part)
        out += held
    return out


def _cited(sentence) -> list:
    found = []
    for run in re.findall(r"\[steps? ([\d,\s\u2013and-]+)\]", sentence, re.I):
        for a, b in re.findall(r"(\d+)(?:\s*[\u2013-]\s*(\d+))?", run):
            found += range(int(a), min(int(b or a), int(a) + 50) + 1)
    return list(dict.fromkeys(found))


class _Step:
    """One step as an answer may cite it: its numbers, and what it can carry."""

    def __init__(self, notebook_id, number, cell):
        from plexora.plugins.scimap.server import agentsteps, notebooks

        self.number, self.name, self.id = number, agentsteps.step_name(cell), cell["id"]
        self.body = notebooks.summary(notebook_id, cell["id"])
        self.table = agentsteps.main_table(self.body, 200) or {}
        self.run = notebooks._shown_run(cell) or {}  # noqa: SLF001
        self.few = agentsteps._few(self.body)  # noqa: SLF001
        unit, contract = self.body.get("unit"), self.body.get("contract")
        unit, contract = unit if isinstance(unit, dict) else {}, contract if isinstance(contract, dict) else {}
        #: A test between samples: what a sentence about groups of them needs.
        self.between = bool(contract.get("tested")) or unit.get("describes") is False
        pairs = self.body.get("pairs")
        across = isinstance(pairs, list) and any(isinstance(p, dict) and p.get("p_adjusted") is not None for p in pairs)
        self.tested = self.between or (across and not self.few)
        #: A script's numbers describe, unless a test of it was written down before it ran.
        self.script = cell.get("tool") == "python"
        if self.script:
            self.between = self.tested = cell["id"] in _declared_scripts(notebook_id)
        self._numbers = None

    def numbers(self) -> list:
        """What the step says and its tables hold. A grid of every pair in every image is left out: nobody is shown
        its numbers, and among thousands of them any number is found."""
        if self._numbers is None:
            found: list = []
            for key, value in self.body.items():
                if key in _NOT_READ:
                    continue
                held: list = []
                _walk(value, held)
                if key in _READ or len(held) <= _GRID:
                    found += held
            _walk(self.table, found)
            _walk((self.run.get("effective") or {}).get("kwargs") or self.run.get("params") or {}, found)
            self._numbers = _sorted(found)
        return self._numbers

    def said(self) -> list:
        """The numbers of its headline alone."""
        found: list = []
        _walk(self.body.get("headline"), found)
        return _sorted(found)

    def ratios(self, loose) -> list:
        """What the levels of two groups in one row make: a writer's own "4 times" or "40% fewer". `loose` (a number
        with no decimals): two rows of one column as well, "twice as many tumor cells as stroma"."""
        names = [str(c) for c in self.table.get("columns") or []]
        levels = [i for i, name in enumerate(names) if _LEVEL.search(name) and not _LOG.search(name)]
        rows = [[r[i] if i < len(r) else None for i in levels] for r in (self.table.get("rows") or [])[:_RATIO_CELLS]]
        lines = rows + [list(c) for c in zip(*rows)] if loose else rows
        lines = [[c for c in line if isinstance(c, (int, float)) and not isinstance(c, bool) and c == c and c]
                 for line in lines]
        out = {abs(x / y) for line in lines for i, x in enumerate(line) for j, y in enumerate(line) if i != j}
        out |= {100 * abs(1 - v) for v in out}
        return sorted(v for v in out if v < 1e6)


def _sorted(found) -> list:
    return sorted({round(abs(float(v)), 12) for v in found if v == v})


def _walk(value, found, log2=False):
    if len(found) >= _MOST or value is None or isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        found.append(value)
        if log2 and abs(value) < 30:
            found += [2.0 ** value, 2.0 ** -value]
    elif isinstance(value, str):
        found += [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", value[:2000])
                  if n.replace(",", "").replace(".", "", 1).isdigit()]
    elif isinstance(value, dict):
        columns, rows = value.get("columns"), value.get("rows")
        if isinstance(columns, list) and isinstance(rows, list) and rows and isinstance(rows[0], (list, tuple)):
            names = [str(c.get("label") or c.get("key") if isinstance(c, dict) else c) for c in columns]
            for row in rows[:5000]:
                for i, cell in enumerate(row):
                    _walk(cell, found, i < len(names) and bool(_LOG.search(names[i])))
            found.append(len(rows))
            return
        # A contract names what its effect is measured in, for the numbers beside it.
        for key, held in value.items():
            _walk(held, found, log2 or bool(_LOG.search(str(key))))
    elif isinstance(value, (list, tuple)):
        if len(value) > _PER_CELL and all(isinstance(v, (int, float)) for v in value[:20]):
            import statistics

            clean = [v for v in value if isinstance(v, (int, float)) and v == v]
            found += [min(clean), max(clean), statistics.median(clean), statistics.fmean(clean), len(clean)] if clean else []
            return
        found.append(len(value))
        for held in value:
            _walk(held, found, log2)


def _near(value, decimals, held, rough) -> bool:
    from bisect import bisect_left

    margin = max(0.5 * 10 ** -decimals + 1e-9, abs(value) * (0.12 if rough else 0))
    at = bisect_left(held, value - margin)
    return at < len(held) and held[at] <= value + margin


def _stated(sentence) -> list:
    """The numbers a sentence states as measured: `(value, decimals, percent, written, rough, ratio)`."""
    from scimappro.catalog import claims as _claims

    bare = _CONFIDENCE.sub("", _NAME.sub(lambda m: " " * len(m.group(0)), _SOURCE.sub("", _CITE.sub("", sentence))))
    out, at = [], 0
    for value, decimals, percent, written in _claims.numbersIn(bare):
        at = bare.find(written, at)
        before, after = bare[:at], bare[at + len(written.rstrip("% ")):]
        at += len(written)
        if not _BOUND.search(before):
            out.append((value, decimals, percent, written, bool(_ROUGH.search(before)), bool(_RATIO.match(after))))
    return out


def _holds(step, stated) -> bool:
    value, decimals, percent, _written, rough, ratio = stated
    held = step.numbers()
    return (_near(value, decimals, held, rough) or (percent and _near(value / 100, decimals + 2, held, rough))
            or (ratio and _near(value, decimals, step.ratios(not decimals), rough)))


def _kind(sentence, steps) -> str | None:
    if sentence.rstrip().endswith("?"):
        return None
    if _ASSUMED.search(sentence):
        return "assumed"
    if _SOURCE.search(sentence) or _KNOWN.search(sentence):
        return "known"
    if _READING.search(sentence):
        return "reading"
    if _NEXT.search(sentence):
        return None
    if not steps:
        return None
    return "tested" if any(s.tested for s in steps) else "observed"


def _terms(notebook_id, document) -> frozenset:
    """The words that name this notebook's groups of samples: the values of its sample columns."""
    from plexora.plugins.scimap.server import designcheck, tools

    rows = tools._sample_rows(document)  # noqa: SLF001
    out = set()
    for column, held in designcheck._columns(rows).items():  # noqa: SLF001
        values = set(held.values())
        if tools._UNIT_NAME.search(column) or not 1 < len(values) <= designcheck.MOST_GROUPS:  # noqa: SLF001
            continue
        for value in values:
            words = re.findall(r"[a-z0-9]+", value.lower().replace("-", " "))
            out |= {w for w in words if len(w) > 2 and not w.isdigit() and w not in _COMMON}
    return frozenset(out | {f"{w}s" for w in out})


#: Words of a group's name that name no group by themselves.
_COMMON = {"yes", "non", "not", "the", "and", "with", "high", "low", "none", "cell", "cells", "image", "tissue", "tumor",
           "normal"}


def _compares(sentence, terms) -> bool:
    """Whether it sets groups of samples against each other. "The largest group of cells" does not."""
    from scimappro.catalog import scope as _scope
    from scimappro.catalog import claims as _claims

    words = set(re.findall(r"[a-z0-9]+", sentence.lower().replace("-", " ")))
    arms = {w for w in _claims.GROUP_WORDS if w.startswith(("respond", "nonrespond", "treated", "untreated", "control", "arm"))}
    named = words & (arms | terms)
    return bool(named) and bool((words - named) & ((_scope.COMPARISON - _claims.GROUP_WORDS) | _COMPARES))


def check(notebook_id, text, facts=None) -> dict:
    """`facts`: what the writer was told about the data (the outline's `data`), whose numbers need no step."""
    from scimappro.catalog import claims as _claims

    from plexora.plugins.scimap.server import store

    document = store.load(notebook_id)
    cells = {i: c for i, c in enumerate(document["cells"], 1) if c.get("tool") != "prepare"}
    opened: dict = {}

    def step(number):
        if number not in opened:
            try:
                opened[number] = _Step(notebook_id, number, cells[number]) if number in cells else None
            except Exception:  # noqa: BLE001 -- not run, or its result is gone: nothing to hold a sentence against
                opened[number] = None
        return opened[number]

    told: list = []
    _walk(facts or {}, told)
    known = _sorted(told)
    parts = sentences(text)
    everywhere = list(dict.fromkeys(n for p in parts for n in _cited(p)))
    limited = bool(_LIMIT.search(str(text or "")))
    terms = _terms(notebook_id, document)
    out, doubts = [], []
    for sentence in parts:
        own = _cited(sentence)
        steps = [s for n in own if (s := step(n))]
        # A sentence without a citation stands on what the answer cites elsewhere.
        behind = steps or [s for n in everywhere if (s := step(n))]
        unread = _SOURCE.search(sentence) or _ASSUMED.search(sentence) or _NEXT.search(sentence)
        stated = [] if unread else _stated(sentence)
        kind = _kind(sentence, steps or (behind if stated else []))
        out.append({"text": sentence[:400], "kind": kind, "steps": [s.id for s in steps]})

        def doubt(rule, why, sentence=sentence):
            doubts.append({"text": _SOURCE.sub("", _CITE.sub("", sentence)).strip()[:300], "rule": rule, "why": why})

        for one in stated:
            if _near(one[0], one[1], known, one[4]) or any(_holds(s, one) for s in behind):
                continue
            # Only a step whose headline says it is named: in a long table any number is found.
            other = next((s for n in cells if (s := step(n)) and s not in behind
                          and _near(one[0], one[1], s.said(), one[4])), None)
            if other is not None:
                if own:  # a sentence citing no step of its own is held by the step that says it
                    doubt("number", f"{one[3]} is not in step {_and(own)}; step {other.number} ({other.name}) says it.")
            elif behind:
                doubt("number", f"{one[3]} is not in step {_and(own or everywhere)}.")
            break
        if kind not in ("observed", "tested"):
            continue
        few = next((s for s in behind if s.few), None)
        if _claims.hasStatistic(sentence) and not re.search(r"\bnot? (?:statistically )?significan", sentence, re.I) \
                and not any(s.tested for s in behind):
            script = any(s.script for s in behind)
            doubt("statistic", "It gives a script's p value as a test, and no test of that script was written down before "
                               "it ran. Say it as a description." if script else "It speaks of significance, and " + (
                                   "too few samples stand behind that step for a test." if few else
                                   "the step behind it tested nothing."))
        elif not limited and _compares(_CITE.sub("", sentence), terms) and not any(s.between for s in behind):
            doubt("comparison", "It compares groups of samples, and no step it cites tested that between samples. Say how "
                                "many patients stand behind it, or run the comparison.")
        if _claims.isCausal(sentence) and not limited and not re.search(r"\bbecause\b", sentence, re.I):
            doubt("cause", "It says why, and a step measures only what. Say it as your reading.")
    doubts += _verdicts(notebook_id, parts)
    return {"sentences": out, "doubts": doubts}


#: Words that say a claim does not hold, or holds only as a trend; and words that say it holds.
_HOLDS_NOT = re.compile(r"\b(?:(?:only )?a trend|trends?|weak(?:ly)?|no longer holds?|does(?:n't| not) hold|"
                        r"not (?:statistically )?significant|no (?:clear |real )?difference|no evidence|not supported|"
                        r"(?:could|can)(?:n't| ?not) (?:show|confirm|say|tell))\b", re.I)
_HOLDS = re.compile(r"\b(?:holds|supported|confirmed|significant(?:ly)?)\b", re.I)
#: The page's words of a claim that holds, and of one that does not (yet).
_UP, _DOWN = ("supported", "one_cohort"), ("weak", "too_little", "against", "mixed", "untested")


def _verdicts(notebook_id, parts) -> list:
    """A sentence about a claim the page shows a word for, that says otherwise: the answer agrees with the page."""
    from plexora.plugins.scimap.server import questions

    try:
        claims = [h for q in questions.ledger(notebook_id)["questions"] for h in q["hypotheses"]
                  if h.get("shown") in (*_UP, *_DOWN) and (h.get("test") or {}).get("row")]
    except Exception:  # noqa: BLE001 -- an answer is never held back for want of the page's words
        return []
    out = []
    for sentence in parts:
        plain = _SOURCE.sub("", _CITE.sub("", sentence)).strip()
        low = plain.casefold()
        named = [h for h in claims if all(str(r).casefold() in low for r in h["test"]["row"])] \
            or [h for h in claims if str(h["test"]["row"][0]).casefold() in low]
        if not named or len({h["shown"] in _UP for h in named}) > 1:
            continue
        h = named[0]
        if h["shown"] in _UP and _HOLDS_NOT.search(plain):
            why = (f"The page shows “{h['word']}” for “{h['text']}”, and this says it does not hold. A test written down "
                   "before it ran is read by its own p value, not the table's adjusted one. Say what the page shows.")
        elif h["shown"] in _DOWN and _HOLDS.search(plain) and not _HOLDS_NOT.search(plain):
            why = f"The page shows “{h['word']}” for “{h['text']}”, and this says it holds. Say what the page shows."
        else:
            continue
        out.append({"text": plain[:300], "rule": "verdict", "why": why})
    return out


def _declared_scripts(notebook_id) -> set:
    """The script steps a test was written down for before they ran."""
    from plexora.plugins.scimap.server import questions

    try:
        held = questions.load(notebook_id)["hypotheses"].values()
    except Exception:  # noqa: BLE001
        return set()
    return {c for h in held if (h.get("test") or {}).get("tool") == "python" and h.get("ran")
            for c in (h["ran"].get("cell"), h["ran"].get("answer")) if c}


def _and(numbers) -> str:
    said = [str(n) for n in numbers]
    return " and ".join([", ".join(said[:-1]), said[-1]]) if len(said) > 1 else "".join(said)


def after_answer(notebook_id, text, facts=None) -> dict | None:
    """`check`, for the end of a turn: None where SCIMAP Pro is too old for it or the notebook is gone."""
    try:
        return check(notebook_id, text, facts)
    except Exception:  # noqa: BLE001 -- an answer never fails for want of its check
        log.warning("an answer could not be checked", exc_info=True)
        return None
