"""An answer held against the steps it cites, by code, after it is written.

    check(notebook_id, text)   `{"sentences": [{text, kind, steps}], "doubts": [{text, rule, why, outcome}], "reach": [...]}`
    given(notebook_id, *what)  what the writer was told in the conversation: a number in it is never taken for made up
    page_word(notebook_id, text, turn)  the page's word for a hypothesis the answer rests on, where something was noticed
                               beside it and nobody recorded a reading: told once a turn, and it lowers nothing

This is an auditor of evidence, not a judge of science (owner, 2026-12-31). A sentence nothing is said of is held by what
was given. A doubt has one of two outcomes:

    contradicted   the results show that it is wrong: a difference told the wrong way round, significance where no
                   test ran. Only this sends an answer back.
    unresolved     it could not be settled here. The reader sees it beside the answer and the writer hears of it with the
                   next message; it never blocks an answer or has it written again. Two live tests: of 26 numbers that
                   sent an answer back none was wrong, and true warnings went with them.

Each sentence is one of the kinds the page tells apart:

    observed   read off a step's result
    tested     a step that tested it across samples says so
    reading    what the writer makes of a result ("this suggests")
    assumed    taken for granted, by a person or the assistant
    known      from outside this data, with its source where one was looked up

and None for a sentence that states nothing (a next step, a question). What is doubted:

    number      a number nothing the writer was given holds, or that is in a step far from the one cited; two numbers told
                side by side that one row of another step holds and no row of the cited one does (the sentence is then
                what that step is, tested or not)
    statistic   significance claimed on a step that ran no test. How many samples stand behind a test that ran is a
                fact the step's reply states; what it is worth is the writer's to judge
    direction   a difference told the wrong way round, where the row says which way its number runs
    overstated  a claim's own row given a word the page keeps for a claim that holds, where the page shows less
                (unresolved: it is read from words)
    pair_p      a p, or significance, told of a pair of cell types set against chance inside images (unresolved): nearly
                any pair of real tissue passes that test, so it is no evidence for the pair

Everything else about an answer is a judgment: whether it says more, or less, than its evidence carries, what confounds it,
what a limit in the record does to it, what to run next. Words cannot be matched for that. It is the writer's, and a second
scientist's who reads the draft (review.py). All this module does for it is `reach`: the steps under a sentence that compares
samples without a test between them or names a cause, so that such a draft is read.

A doubt is worded for whoever wrote the sentence: the assistant is told before its next message
(`assistant._catch_up`). The rules for numbers and words are SCIMAP Pro's (`ai/_mcp/_claims.py`), read here from a
notebook's steps instead of a session's runs. When in doubt about the doubt, nothing is said: a wrong alarm costs
more trust than a missed one.
"""

from __future__ import annotations

import logging
import math
import re

log = logging.getLogger("plexora.scimap.answercheck")

#: What the results show to be wrong; every other doubt is unresolved.
CONTRADICTED = ("direction", "statistic")
#: The numbers each notebook's assistant was given since this process started, and the most kept of one notebook.
_GIVEN: dict = {}
MOST_GIVEN = 200_000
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
_ROUGH = re.compile(r"(?:\b(?:about|around|roughly|nearly|almost|approximately|some|close to)|[~\u2248])\s*$", re.I)
_BOUND = re.compile(r"\b(?:under|over|below|above|at least|at most|up to|more than|less than|fewer than|greater than)\s*$", re.I)
#: What makes a number a ratio the writer may have worked out: "4 times", "40% fewer".
_RATIO = re.compile(r"^\s*(?:times\b|-?fold\b|x\b|\u00d7|(?:%|percent)\s+(?:\w+\s+)?(?:lower|higher|fewer|more|less|smaller|"
                    r"larger|rarer|drop|fall|rise|increase|decrease|reduction))", re.I)
_LEVEL = re.compile(r"mean|median|average|%|share|cells|count|distance|density", re.I)
#: Words that compare, beside SCIMAP Pro's own, and the ones there that name a group instead.
_COMPARES = {"fewer", "rarer", "commoner", "larger", "smaller", "closer", "farther", "than", "against", "twice", "half",
             "times", "rare", "gone", "absent"}
#: A name that states a logarithm, with its base where it states one: "Share ratio (log2)", "log_ratio", "logFC", "ln fold".
#: The letters inside another word ("catalog") are none.
_LOG = re.compile(r"(?<![A-Za-z])(?:(?:[Ll]og|LOG)(?:ged|_?(2|10|e)(?!\d))?|(ln))(?![a-z])")
_BASES = {"2": (2.0,), "10": (10.0,), "e": (math.e,)}
#: The scales a tested row's effect and interval are told on, beside log2 (`_rescaled`).
_LN2, _LOG10_2 = math.log(2), math.log10(2)
#: A name with a number in it is no measurement: Ki-67, PD-L1, IL-17A, CD8.
_NAME = re.compile(r"\b[A-Za-z][A-Za-z]*[-\u2011 ]?(?:alpha|beta)?-\d+\w*|\b[A-Za-z]+\d+\w*")
#: Images, patients or steps named by number: "images 01 and 11", "steps 2-4".
_NAMED = re.compile(r"\b(?:images?|samples?|patients?|donors?|mice|mouse|slides?|steps?|clusters?|regions?|groups?|ROIs?)[ _#-]?\d+\b"
                    r"(?:(?:\s*[,&/\u2013-]\s*|,?\s+(?:and|or|to)\s+)#?\d+\b(?!\s*(?:%|percent|times|fold|cells|\.\d)))*", re.I)
#: A p value as the app's own tables and headlines write it, "p 0.0035" and "adjusted p 0.04", which SCIMAP Pro's rule
#: (a p beside "=", "<" or "of") does not read. The number is kept: a tested step behind the sentence has to hold it.
_P_SAID = re.compile(r"\b[pq](?:[\s-]*values?)?\s*(?:=|:|of|is|was)?\s*(\d*\.\d+(?:e-?\d+)?|\d+e-\d+)", re.I)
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


def cited(sentence) -> list:
    found = []
    for run in re.findall(r"\[steps? ([\d,\s\u2013and-]+)\]", sentence, re.I):
        for a, b in re.findall(r"(\d+)(?:\s*[\u2013-]\s*(\d+))?", run):
            found += range(int(a), min(int(b or a), int(a) + 50) + 1)
    return list(dict.fromkeys(found))


class _Step:
    """One step as an answer may cite it: its numbers, and what it can carry."""

    def __init__(self, notebook_id, number, cell):
        from plexora.plugins.scimap.server import agentsteps, notebooks

        self.number, self.name, self.id, self.tool = number, agentsteps.step_name(cell), cell["id"], cell.get("tool")
        self.body = notebooks.summary(notebook_id, cell["id"])
        self.table = agentsteps.main_table(self.body, 200) or {}
        self.run = notebooks._shown_run(cell) or {}  # noqa: SLF001
        #: A test between samples: what a sentence about groups of them needs.
        self.between = agentsteps.between(self.body)
        pairs = self.body.get("pairs")
        contract = self.body.get("contract") if isinstance(self.body.get("contract"), dict) else {}
        # A zone, patches or hotspots set against chance inside each image carry no pairs (`headlines.seen_against`).
        across = (isinstance(pairs, list) and any(isinstance(p, dict) and p.get("p_adjusted") is not None for p in pairs)) \
            or bool(contract.get("chance_seen") and (contract.get("across_images") or {}).get("tested"))
        #: Any test at all. Over how many samples it ran is a fact for whoever weighs it, not a reason to doubt here.
        self.tested = self.between or across
        #: A script's numbers describe, unless a test of it was written down before it ran.
        self.script = cell.get("tool") == "python"
        if self.script:
            self.between = self.tested = cell["id"] in _declared_scripts(notebook_id)
        #: What the page's word for a sentence reads: a test that by its own account cannot reach significance on
        #: these samples ("this describes") ran, and shows nothing.
        contract = self.body.get("contract") if isinstance(self.body.get("contract"), dict) else {}
        self.shows = bool(self.tested) and contract.get("can_reach_alpha") is not False
        #: Pairs set against chance inside each image: their p describes, and is no evidence for a pair.
        self.chance_pairs = bool(contract.get("chance_model")) and not self.between
        self._numbers = self._from_test = None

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
            found += _rescaled(self)
            self._numbers = _sorted(found)
        return self._numbers

    def from_test(self):
        """The step as its tested rows alone hold it: the rows of its table that carry a p, the pairs tested across
        images, and its headline. What the page's "tested" is read against: a share from a row no test reached, or a
        count told under a step that also holds a test, was not tested. The step itself where no row can be told
        apart from another."""
        if self._from_test is None:
            import copy

            from plexora.plugins.scimap.server import howtested

            columns = [c for c in self.table.get("columns") or [] if isinstance(c, dict)]
            at = [i for i in (howtested._column(columns, ("p", "pval"), ("p",)),  # noqa: SLF001
                              howtested._column(columns, ("padj", "pval_adj"), ("adjusted p",))) if i is not None]
            pairs = self.body.get("pairs") if isinstance(self.body.get("pairs"), list) else []
            # Pairs set against chance inside each image are described, whatever the test across the images gave
            # (howtested.py): a sentence that tells one of their numbers is what was seen, not tested.
            chance = bool(((self.body.get("contract") or {}) if isinstance(self.body.get("contract"), dict) else {}).get("chance_model"))
            tested = [] if chance else [q for q in pairs if isinstance(q, dict) and q.get("p_adjusted") is not None]
            if chance and not at:
                view = copy.copy(self)
                view.table, view._numbers = {**self.table, "rows": []}, []
                self._from_test = view
            elif not at and not tested:
                self._from_test = self
            else:
                view = copy.copy(self)
                rows = [r for r in self.table.get("rows") or [] if any(howtested._number(r, i) is not None for i in at)]  # noqa: SLF001
                view.table = {**self.table, "rows": rows}
                found: list = []
                _walk(view.table, found)
                _walk(tested, found)
                _walk(self.body.get("headline"), found)
                found += _rescaled(self)
                view._numbers = _sorted(found)
                self._from_test = view
        return self._from_test

    def said(self) -> list:
        """The numbers of its headline alone."""
        found: list = []
        _walk(self.body.get("headline"), found)
        return _sorted(found)

    def levels(self) -> list:
        """Each row's levels: what its table holds for each group (a mean, a median, a share), for two numbers told
        side by side ("41% against 14%")."""
        names = [str(c) for c in self.table.get("columns") or []]
        at = [i for i, name in enumerate(names) if _LEVEL.search(name) and not _LOG.search(name)]
        rows = [[r[i] for i in at if i < len(r) and isinstance(r[i], (int, float)) and not isinstance(r[i], bool) and r[i] == r[i]]
                for r in (self.table.get("rows") or [])]
        return [r for r in rows if len(r) > 1]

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


def _bases(name) -> tuple:
    """The bases a column or a key may be a logarithm in, by its name: the one it states, each of 2, e and 10 where it
    states none ("logFC"), and none where it is no logarithm."""
    said = _LOG.search(str(name))
    if not said:
        return ()
    return (math.e,) if said.group(2) else _BASES.get(said.group(1)) or (2.0, math.e, 10.0)


def _rescaled(step) -> list:
    """A tested row's effect and interval as a writer may tell them: as times, as a share more or less, and in the other
    logarithms. The row states its own scale (`questions.tested_rows`): an interval held as log2 under "95% low" was
    taken for missing when told as times (live, 2027-01-01). Where a table holds a ratio itself (a hazard ratio), this
    is the reverse."""
    from plexora.plugins.scimap.server import questions

    try:
        rows = questions.tested_rows(step.tool, step.body)
    except Exception:  # noqa: BLE001 -- a result in no form this reads: its numbers stand as they are
        return []
    out = []
    for row in rows[:_GRID]:
        if row.get("scale") != "log2":
            continue
        for v in (row.get("effect"), row.get("lo"), row.get("hi")):
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) < 30:
                out += [2.0 ** v, 2.0 ** -v, 2.0 ** v - 1, v * _LN2, v * _LOG10_2]
    return out


def _walk(value, found, bases=()):
    """`bases`: the value is a logarithm in one of these, and what it is the logarithm of is held too."""
    if len(found) >= _MOST or value is None or isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        found.append(value)
        if abs(value) < 30:
            found += [b ** v for b in bases for v in (value, -value)]
    elif isinstance(value, str):
        found += [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", value[:2000])
                  if n.replace(",", "").replace(".", "", 1).isdigit()]
    elif isinstance(value, dict):
        columns, rows = value.get("columns"), value.get("rows")
        if isinstance(columns, list) and isinstance(rows, list) and rows and isinstance(rows[0], (list, tuple)):
            names = [str(c.get("label") or c.get("key") if isinstance(c, dict) else c) for c in columns]
            for row in rows[:5000]:
                for i, cell in enumerate(row):
                    _walk(cell, found, _bases(names[i]) if i < len(names) else ())
            found.append(len(rows))
            return
        # A contract names what its effect is measured in, for the numbers beside it.
        for key, held in value.items():
            _walk(held, found, bases or _bases(key))
    elif isinstance(value, (list, tuple)):
        if len(value) > _PER_CELL and all(isinstance(v, (int, float)) for v in value[:20]):
            import statistics

            clean = [v for v in value if isinstance(v, (int, float)) and v == v]
            found += [min(clean), max(clean), statistics.median(clean), statistics.fmean(clean), len(clean)] if clean else []
            return
        found.append(len(value))
        for held in value:
            _walk(held, found, bases)


def _near(value, decimals, held, rough) -> bool:
    from bisect import bisect_left

    margin = max(0.5 * 10 ** -decimals + 1e-9, abs(value) * (0.12 if rough else 0))
    at = bisect_left(held, value - margin)
    return at < len(held) and held[at] <= value + margin


def _stated(sentence) -> list:
    """The numbers a sentence states as measured: `(value, decimals, percent, written, rough, ratio)`."""
    from scimappro.catalog import claims as _claims

    bare = _CONFIDENCE.sub("", re.sub(f"{_NAMED.pattern}|{_NAME.pattern}", lambda m: " " * len(m.group(0)), _SOURCE.sub("", _CITE.sub("", sentence)), flags=re.I))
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


def _side_by_side(stated) -> list:
    """The numbers a sentence sets side by side: two in a row, both a percentage or neither, neither a ratio."""
    return [(a, b) for a, b in zip(stated, stated[1:]) if a[2] == b[2] and not (a[5] or b[5])]


def _in_one(pair, lines) -> bool:
    """Whether one line of numbers holds both of a pair."""
    def near(one, held):
        value, decimals, percent, _written, rough, _ratio = one
        return _near(value, decimals, held, rough) or (percent and _near(value / 100, decimals + 2, held, rough))

    return any(all(near(one, _sorted(line)) for one in pair) for line in lines)


def _from_elsewhere(stated, steps, others) -> list:
    """`[(pair, step)]`: two numbers told side by side under a citation, which no row or column of the cited steps holds
    together and one row of exactly one other analysis does. A number alone is found in any long table, so only a pair in
    one row says where it came from; when two analyses hold it, nothing is said. `others`: `[(step, steps of its
    analysis)]`."""
    out = []
    for pair in _side_by_side(stated):
        if any(_in_one(pair, [*rows, *map(list, zip(*rows))]) for s in steps if (rows := s.levels())):
            continue
        found = [(s, same) for s, same in others if _in_one(pair, s.levels())]
        if found and all(s.number in (found[-1][0].number, *found[-1][1]) for s, _ in found):
            out.append((pair, found[-1][0]))
    return out


def _kind(sentence, steps, every=False, stated=()) -> str | None:
    """What the page calls a sentence. For display only: no check depends on a sentence's wording being careful.
    `every`: the steps are the ones its numbers came from, and it is tested only where each of them is.
    `stated`: its numbers. It is tested where one of them is a tested row's: citing a step that holds a test does not
    make a count, or a share no test reached, tested."""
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
    if not (all if every else any)(s.shows for s in steps):
        return "observed"
    return "tested" if any(_holds(s.from_test(), one) for s in steps if s.shows for one in stated) else "observed"


def _name(text) -> str:
    """A name as it is looked for in a sentence: "Non-responder" and "non_responder" are "non responder"."""
    return " ".join(re.sub(r"[-_\u2011]+", " ", str(text).casefold()).split())


def _groups(document) -> frozenset:
    """The names of this notebook's groups of samples: the values of its sample columns, whole, as the data has them."""
    from plexora.plugins.scimap.server import designcheck, tools

    rows = tools._sample_rows(document)  # noqa: SLF001
    out = set()
    for column, held in designcheck._columns(rows).items():  # noqa: SLF001
        values = set(held.values())
        if tools._UNIT_NAME.search(column) or not 1 < len(values) <= designcheck.MOST_GROUPS:  # noqa: SLF001
            continue
        out |= {_name(v) for v in values}
    # Too short to tell from a word of the sentence, unless it is in a script where one sign is a word.
    return frozenset(n for n in out if (len(n) > 2 or not n.isascii()) and not n.isdigit())


def _without(low, names) -> tuple:
    """`(found, rest)`: whether a sentence (as `_name` gives it) holds one of the names, in one number or the other, and
    the sentence without them."""
    found = False
    for name in sorted(names, key=len, reverse=True):
        before = r"(?<![a-z0-9])" if name[0].isascii() else ""
        after = r"s?(?![a-z0-9])" if name[-1].isascii() else ""
        low, n = re.subn(before + re.escape(name) + after, " ", low)
        found = found or bool(n)
    return found, low


def _compares(sentence, groups, grouped=False) -> bool:
    """Whether it sets groups of samples against each other. "The largest group of cells" does not. `groups`: their
    names from the data (`_groups`, and the groups of the steps behind the sentence). `grouped`: a step the sentence
    cites set groups side by side, so the sentence need not spell their names as the data does ("R" for responders)."""
    from scimappro.catalog import scope as _scope
    from scimappro.catalog import claims as _claims

    named, rest = _without(_name(sentence), groups)
    return (named or grouped) and bool(
        set(re.findall(r"[a-z0-9]+", rest)) & ((_scope.COMPARISON - _claims.GROUP_WORDS) | _COMPARES))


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

    claims = _claimed(notebook_id)
    beside = _beside(cells, claims)
    rests = _rests_on(cells)
    told: list = []
    _walk(facts or {}, told)
    _walk(_noticed(notebook_id), told)
    _walk([h["said"] for h in claims] + [str(o.get("note") or "") for h in claims for o in h["objections"]], told)
    known = sorted({*_sorted(told), *_GIVEN.get(notebook_id, ())})
    parts = sentences(text)
    everywhere = list(dict.fromkeys(n for p in parts for n in cited(p)))
    groups = _groups(document)
    out, doubts, reach = [], [], []
    for sentence in parts:
        own = cited(sentence)
        steps = [s for n in own if (s := step(n))]
        # A sentence without a citation stands on what the answer cites elsewhere.
        behind = steps or [s for n in everywhere if (s := step(n))]
        unread = _SOURCE.search(sentence) or _ASSUMED.search(sentence) or _NEXT.search(sentence)
        stated = [] if unread else _stated(sentence)
        # Numbers told side by side under a citation that another step's row holds, and the cited one does not: the
        # sentence is what that step is (tested or not), whatever the cited one is.
        with_own = [*steps, *(s for b in steps for n in beside.get(b.number, ()) if (s := step(n)))]
        moved = _from_elsewhere(stated, with_own, [
            (s, beside.get(n, ())) for n in cells if (s := step(n)) and s not in with_own]) if own and len(stated) > 1 else []
        kind = _kind(sentence, list(dict.fromkeys(s for _, s in moved)) if moved else steps or (behind if stated else []),
                     every=bool(moved), stated=stated)
        out.append({"text": sentence[:400], "kind": kind, "steps": [s.id for s in steps]})

        def doubt(rule, why, sentence=sentence, **more):
            doubts.append({"text": _SOURCE.sub("", _CITE.sub("", sentence)).strip()[:300], "rule": rule, "why": why, **more})

        for (a, b), other in moved:
            doubt("number", f"{a[3]} and {b[3]} are in step {other.number} ({other.name}), not step {_and(own)}.",
                  steps=list(own), other={"number": other.number, "name": other.name})
        for one in () if moved else stated:
            if _near(one[0], one[1], known, one[4]) or any(_holds(s, one) for s in behind):
                continue
            # One analysis makes two steps (the shares, then their comparison), and its numbers come back together.
            if any(_holds(s, one) for b in behind for n in beside.get(b.number, ()) if (s := step(n))):
                continue
            # A comparison of shares and the step that holds each sample's own shares of the same labels, on the same
            # cells: "every image at 32% or higher" is read off the values the test was made from (2027-01-01). A share
            # as that step holds it: a count or a ratio ("3.5 times") is among so many shares by chance.
            if one[2] and not one[5] and any(
                    _near(one[0], one[1], s.numbers(), one[4]) or _near(one[0] / 100, one[1] + 2, s.numbers(), one[4])
                    for b in behind for n in rests.get(b.number, ()) if (s := step(n))):
                continue
            # Only a step whose headline says it is named: in a long table any number is found.
            other = next((s for n in cells if (s := step(n)) and s not in behind
                          and _near(one[0], one[1], s.said(), one[4])), None)
            if other is not None:
                if own:  # a sentence citing no step of its own is held by the step that says it
                    # The number, and the steps held against it, apart: the page says them in its own sentence.
                    doubt("number", f"{one[3]} is in step {other.number} ({other.name}), not step {_and(own)}.",
                          says=one[3], steps=list(own), other={"number": other.number, "name": other.name})
            elif behind:
                doubt("number", f"{one[3]} is not in step {_and(own or everywhere)}.", says=one[3], steps=list(own or everywhere))
            break
        # Careful wording exempts nothing: "may be significant (p = 0.03)" reports a statistic all the same.
        if unread or not (steps or stated and behind) or sentence.rstrip().endswith("?"):
            continue
        said_p = [(float(m), len(m.partition(".")[2].partition("e")[0]) + int((m.lower().partition("e-")[2]) or 0), m)
                  for m in _P_SAID.findall(sentence)]
        tests = [s for s in behind if s.tested]
        if (said_p or _claims.hasStatistic(sentence)) and not tests \
                and not re.search(r"\bnot? (?:statistically )?significan", sentence, re.I):
            doubt("statistic", "It gives a script's p value as a test, and no test of that script was written down before "
                               "it ran." if any(s.script for s in behind) else
                  "It speaks of significance, and the step behind it tested nothing.")
        elif (said_p or _claims.hasStatistic(sentence)) and any(s.chance_pairs for s in tests) and not re.search(r"\bnot? (?:statistically )?significan", sentence, re.I) \
                and not any(not s.chance_pairs and (not said_p or any(_near(v, d, s.numbers(), False) for v, d, _ in said_p))
                            for s in tests):
            # A pair's p against chance inside images, told as evidence: nearly any pair of real tissue passes it.
            inside = [s.number for s in tests if s.chance_pairs]
            doubt("pair_p", f"Step {_and(inside)} is set against chance inside each image. Nearly any real tissue passes "
                            "that, so its p is no evidence; a comparison between groups of patients is.", steps=inside)
        elif said_p and not any(_near(v, d, s.numbers(), False) for v, d, _ in said_p for s in tests):
            # A p a script printed, told beside a tested step: the test behind the sentence did not give it.
            doubt("statistic", f"p {said_p[0][2]} is not a p of the test in step {_and([s.number for s in tests])}.",
                  says=said_p[0][2], steps=[s.number for s in tests])
        own_groups = {_name(g) for s in behind for g in (s.body.get("contract") or {}).get("groups") or ()}
        grouped = any((s.body.get("contract") or {}).get("groups") for s in steps)
        if _claims.isCausal(sentence) or _compares(_CITE.sub("", sentence), groups | own_groups, grouped) \
                and not any(s.between for s in behind):
            reach += [s.number for s in behind]
    # An answer that cites no step is held to the steps of the claims it may speak of.
    told_of = {s["cell_id"] for h in claims for s in h.get("steps") or ()}
    said_of = everywhere or [n for n, c in cells.items() if c["id"] in told_of]
    near = [s for n in dict.fromkeys(m for n in said_of for m in (n, *beside.get(n, ()))) if (s := step(n))]
    tested = _tested(near)
    doubts += _directions(parts, tested)
    doubts += _overstated(claims, parts, {n for _, rows in tested for r in rows for n in _parts(r["label"])})
    for d in doubts:
        d["outcome"] = "contradicted" if d["rule"] in CONTRADICTED else "unresolved"
    return {"sentences": out, "doubts": sorted(doubts, key=lambda d: d["outcome"]), "reach": list(dict.fromkeys(reach))}


def given(notebook_id, *what) -> None:
    """Numbers the writer was handed outside the steps: a look at cells, a picture, a paper."""
    found: list = []
    for one in what:
        try:
            _small(one, found)
        except Exception:  # noqa: BLE001 -- what cannot be read is not known, and doubts nothing by itself
            log.debug("a result was not read for its numbers", exc_info=True)
    held = _GIVEN.setdefault(notebook_id, set())
    if len(held) < MOST_GIVEN:
        held.update(_sorted(found))


def _small(value, found) -> None:
    """The numbers of a result, part by part, without its grids: among thousands any number is found."""
    held: list = []
    _walk(value, held)
    if len(held) <= _GRID:
        found += held
    elif isinstance(value, (dict, list, tuple)):
        for one in value.values() if isinstance(value, dict) else value:
            if isinstance(one, (dict, list, tuple, str)):
                _small(one, found)


def _beside(cells, claims) -> dict:
    """`{step: the steps of the same analysis}`: what was run to test one claim, and a comparison with the result it
    compares."""
    from plexora.plugins.scimap.server import notebooks, questions

    ran = {n: (notebooks._shown_run(c) or {}).get("effective") or {} for n, c in cells.items()}  # noqa: SLF001
    made = {str(r["label"]): n for n, r in ran.items() if r.get("label")}
    at = {c["id"]: n for n, c in cells.items()}
    groups = [{at[s["cell_id"]] for s in h.get("steps") or () if s["cell_id"] in at} for h in claims]
    groups += [{n, made[str(result)]} for n, r in ran.items() if questions.compares(cells[n])
               and str(result := (r.get("inputs") or {}).get("result")) in made]
    return {n: sorted(set().union(*(g for g in groups if n in g)) - {n}) for n in cells}


def _rests_on(cells) -> dict:
    """`{test: the steps its values came from}` (`_made_from`), for every test between samples."""
    from plexora.plugins.scimap.server import notebooks, questions

    ran = {n: (notebooks._shown_run(c) or {}).get("effective") or {} for n, c in cells.items()}  # noqa: SLF001
    return {n: _made_from(cells, ran, n) for n in cells if questions.compares(cells[n])}


def _made_from(cells, ran, test) -> list:
    """The steps whose values a test between samples was computed from: those the registry pairs with that test
    (`statistics.between_groups`) on the column of labels it reads, on the same cells."""
    from plexora.plugins.scimap.server import registry

    reads = (ran[test].get("inputs") or {}).get("source")
    what = (ran[test].get("display") or {}).get("what")
    if not reads or (ran[test].get("inputs") or {}).get("result"):
        return []
    out = []
    for n, cell in cells.items():
        if n == test or (cell.get("data_id") or "main") != (cells[test].get("data_id") or "main"):
            continue
        try:
            pairing = (registry.record(cell["tool"]).get("statistics") or {}).get("between_groups") or {}
        except KeyError:
            continue
        own = {"@label": ran[n].get("label"), "@source": (ran[n].get("inputs") or {}).get("source")}
        asks = {k: own.get(v, v) if isinstance(v, str) else v for k, v in (pairing.get("params") or {}).items()}
        if cells[test].get("tool") in (pairing.get("tool"), *(pairing.get("also") or ())) \
                and asks.get("what") == what and asks.get("source") == reads:
            out.append(n)
    return out


def _claimed(notebook_id) -> list:
    """The notebook's hypotheses as the page shows them, those with a declared row."""
    from plexora.plugins.scimap.server import questions

    try:
        return [h for q in questions.ledger(notebook_id)["questions"] for h in q["hypotheses"] if (h.get("test") or {}).get("row")]
    except Exception:  # noqa: BLE001 -- an answer is never held back for want of the page's words
        log.debug("the questions were not read", exc_info=True)
        return []


def _noticed(notebook_id) -> list:
    """What the second look told the writer: its numbers are in no step."""
    from plexora.plugins.scimap.server import secondlook

    try:
        return [d["seen"] for d in secondlook.everywhere(notebook_id)["doubts"]]
    except Exception:  # noqa: BLE001
        log.debug("the second look was not read", exc_info=True)
        return []


#: A sentence that denies, supposes or asks: nothing is read from its words.
_UNSURE = re.compile(r"\b(?:not?|nor|neither|never|if|whether|unless|without)\b|n't\b|\?\s*$", re.I)
#: The page's words of a claim that holds, and of one that does not (yet).
_UP, _DOWN = ("supported", "one_cohort"), ("weak", "not_shown", "too_little", "against", "mixed", "untested")


def _plain(sentence) -> str:
    return _SOURCE.sub("", _CITE.sub("", sentence)).strip()


def _named_in(low, names) -> set:
    """The names a sentence (in lower case) holds, the longest first: "CD8 T cell" is not also a "T cell"."""
    out = set()
    for n in sorted(map(str, names), key=len, reverse=True):
        stem = re.sub(r"s$", "", n.casefold())
        if stem and stem in low:
            out.add(n)
            low = low.replace(stem, "\0" * len(stem))
    return out


def _parts(label) -> list:
    """The cell types or markers a row's label names."""
    return re.split(r" next to | to |::", str(label))


def _tested(steps) -> list:
    """`(groups, rows)` of the steps that compare two groups."""
    from plexora.plugins.scimap.server import questions

    out = []
    for s in steps:
        groups = [str(g) for g in (s.body.get("contract") or {}).get("groups") or ()]
        if len(groups) == 2:
            out.append((groups, questions.tested_rows(s.tool, s.body)))
    return out


def _overstated(claims, parts, known=()) -> list:
    """A sentence that names a claim's own row and gives it one of the page's words for a claim that holds, where the page
    shows a word for one that does not (yet). It is read from words, so it is never more than unresolved: shown beside the
    answer, not sent back. A sentence that says less than the page is a judgment: the writer may have a reason. `known`:
    everything the steps' rows name, so that a sentence about another pair is not taken for the claim's."""
    from plexora.plugins.scimap.server import words

    holds = re.compile(r"\b(?:" + "|".join(sorted((re.escape(words.SHOWN[k][0]) for k in _UP), key=len, reverse=True)) + r")\b", re.I)
    claims = [h for h in claims if h.get("shown") in (*_UP, *_DOWN)]
    names = {*known, *(r for h in claims for r in h["test"]["row"])}
    out = []
    for sentence in parts:
        plain = _plain(sentence)
        said = holds.search(re.sub(r"\([^)]*\)", "", plain))
        if not said or _UNSURE.search(re.sub(r"\([^)]*\)", "", plain)):
            continue
        others = _named_in(plain.casefold(), names)
        named = [h for h in claims if others == set(h["test"]["row"])]
        if not named or any(h["shown"] in _UP for h in named):
            continue
        h = named[0]
        out.append({"text": plain[:300], "rule": "overstated", "why": (
            f"The page shows \u201c{h['word']}\u201d for \u201c{h['text']}\u201d, and this says \u201c{said.group(0).lower()}\u201d. "
            f"{h.get('said') or ''}").strip()})
    return out


#: Words for more and less of an amount, and of a distance. Each is held only against a row that says its number is one.
_WAYS = {"amount": (re.compile(r"\b(?:more|higher|greater|larger|commoner)\b", re.I),
                    re.compile(r"\b(?:less|lower|fewer|smaller|rarer)\b", re.I)),
         "distance": (re.compile(r"\b(?:farther|further)\b", re.I), re.compile(r"\b(?:closer|nearer)\b", re.I))}


def _directions(parts, tested) -> list:
    """A difference between two groups told the wrong way round: "farther in control than in treated" where the step has
    it farther in treated. A row says what more of its number is (`way`: an amount, or a distance); "closer" is held
    only against a distance and "higher" only against an amount, and a row that does not say is held against nothing:
    cells that sit closer have a higher neighbor score."""
    out = []
    for sentence in parts if tested else ():
        plain = _plain(sentence)
        counts = {way: (len(up.findall(plain)), len(down.findall(plain))) for way, (up, down) in _WAYS.items()}
        if sum(map(sum, counts.values())) != 1 or _UNSURE.search(re.sub(r"\([^)]*\)", "", plain)):
            continue
        way = next(w for w, c in counts.items() if sum(c))
        more = counts[way][0]
        for groups, rows in tested:
            a, b = (re.escape(g) for g in groups)
            said = re.search(rf"\bin (?:the )?({a}|{b})\b.{{0,40}}?\bthan\b(?: in)?(?: the)? ({a}|{b})\b", plain, re.I)
            if not said or said.group(1).casefold() == said.group(2).casefold():
                continue
            low = plain.casefold()
            about = []
            for r in rows:
                names = _parts(r["label"])
                at = [low.find(re.sub(r"s$", "", n.casefold())) for n in names]
                # Every name once, in the row's order: "CD8 T cells sit farther from CD4 T cells" is not the row from CD4.
                if r.get("effect") and r.get("way") == way and r.get("of") in groups and -1 not in at and at == sorted(set(at)):
                    about.append((len(names), len(r["label"]), r))
            about = [r for n, size, r in about if (n, size) == max((n, size) for n, size, _ in about)]
            ways = {(r["effect"] > 0) == (said.group(1).casefold() == r["of"].casefold()) for r in about}
            if ways == {not more}:
                r = about[0]
                less_of = next(g for g in groups if g != r["of"])
                up, down = (r["of"], less_of) if r["effect"] > 0 else (less_of, r["of"])
                out.append({"text": plain[:300], "rule": "direction", "why": (
                    f"It is the other way round: {r['label']} is {'farther' if way == 'distance' else 'higher'} in {up} than in {down}.")})
                break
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


#: The hypotheses each turn was told the page's word of (`page_word`), by notebook: `(turn, {hypothesis})`, the last turn's.
_WORD_TOLD: dict = {}


def page_word(notebook_id, text, turn=None) -> dict | None:
    """The page's word for a hypothesis an answer rests on, where the word holds, something was noticed in what it rests on
    and nobody has recorded a reading of it: `{hypothesis, word, note}`, once a turn for each hypothesis (`turn`: any key
    of the turn). Nothing of the answer's words is read: it cites a step behind the hypothesis (its test's steps, or a
    check made in the turn that asked its question), and whether it holds the hypothesis lower is the writer's to say."""
    from plexora.plugins.scimap.server import questions, store

    numbers = cited(" ".join(sentences(text)))
    if not numbers:
        return None
    try:
        cells = store.load(notebook_id)["cells"]
        asked = questions.ledger(notebook_id)["questions"]
        turns = {q["id"]: [list(t) for t in q.get("turns") or ()] for q in questions.load(notebook_id)["questions"]}
    except Exception:  # noqa: BLE001 -- an answer is never held back for want of the page's words
        log.debug("the questions were not read", exc_info=True)
        return None
    own = {cells[n - 1]["id"] for n in numbers if 1 <= n <= len(cells)}
    told = _WORD_TOLD.get(notebook_id)
    told = told[1] if told and told[0] == turn else set()
    for q in asked:
        checks = {c["id"] for c in cells if (c.get("by") or {}).get("role") == "check"
                  and [c["by"].get("conversation"), c["by"].get("turn")] in turns.get(q["id"], ())}
        for h in q["hypotheses"]:
            if not h.get("mark") or h["id"] in told or not own & ({s["cell_id"] for s in h["steps"]} | checks):
                continue
            _WORD_TOLD[notebook_id] = (turn, told | {h["id"]})
            return {"hypothesis": h["id"], "word": h["word"], "note": (
                f"[Before this answer is shown: the page reads \u201c{h['word']}\u201d for [{h['id']}] \u201c{h['text'].rstrip('.')}\u201d. "
                f"Noticed in what it rests on: {h['mark']['text']} If this answer holds it lower than the page does, record "
                "that with its reason (scimap_record_question, kind critique, that id); if not, record nothing. Then give "
                "the whole answer again. Nobody has seen this draft: speak neither of it nor of the page's word.]")}
    return None


def after_answer(notebook_id, text, facts=None) -> dict | None:
    """`check`, for the end of a turn: None where SCIMAP Pro is too old for it or the notebook is gone."""
    try:
        return check(notebook_id, text, facts)
    except Exception:  # noqa: BLE001 -- an answer never fails for want of its check
        log.warning("an answer could not be checked", exc_info=True)
        return None
