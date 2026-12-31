"""An answer held against the results it cites, before anyone reads it.

    before_showing(answer_text, sources, numbers)   {ok, doubts: [{text, rule, why}], retry_hint}

Its writer gets one retry: when `ok` is false the host sends `retry_hint` back once, and shows what comes next with
whatever doubts are left. This is the reviewer, and it is code. Six things are doubted:

    number      a number no cited result holds
    comparison  groups of samples compared on a result that did not test between samples
    statistic   significance claimed on a result with no test behind it
    cause       a cause stated as a result
    source      a source cited that no search returned
    quote       words quoted from a source that does not hold them

When in doubt about the doubt nothing is said: a wrong alarm costs a paid retry and some trust. A reading ("this
suggests"), an assumption, a next step and a question state no result, and an answer that names its own limit ("each
group is one patient") has already said what the comparison rule would.

Citations are written as the notebook's assistant writes them: `[step 4]`, `[steps 2 and 5]`, `[src_1a2b]`.
"""

from __future__ import annotations

import re
from bisect import bisect_left

from .. import lookups
from . import sentences as _sentences

MOST_DOUBTS = 4
_CITE = re.compile(r"\s*\[steps? [\d,\s\u2013and-]+\]", re.I)
_SOURCE = re.compile(r"\[?\b(src_\w+)\]?")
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
                    r"trend|not tested|no test|cannot (?:tell|say|be)|can't (?:tell|say|be)|not significant|"
                    r"describes? (?:these|only)|may be that patient|by chance alone)\b", re.I)
_NOT_SIGNIFICANT = re.compile(r"\bnot? (?:statistically )?significan", re.I)
_ROUGH = re.compile(r"(?:\b(?:about|around|roughly|nearly|almost|approximately|some|close to)|[~\u2248])\s*$", re.I)
_BOUND = re.compile(r"\b(?:under|over|below|above|at least|at most|up to|more than|less than|fewer than|greater than)"
                    r"\s*$", re.I)
#: What makes a number a ratio the writer may have worked out: "4 times", "40% fewer".
_RATIO = re.compile(r"^\s*(?:times\b|-?fold\b|x\b|\u00d7|(?:%|percent)\s+(?:\w+\s+)?(?:lower|higher|fewer|more|less|"
                    r"smaller|larger|rarer|drop|fall|rise|increase|decrease|reduction))", re.I)
#: A name with a number in it is no measurement: Ki-67, PD-L1, IL-17A, CD8.
_NAME = re.compile(r"\b[A-Za-z][A-Za-z]*[-\u2011 ]?(?:alpha|beta)?-\d+\w*|\b[A-Za-z]+\d+\w*")
_CONFIDENCE = re.compile(r"\b9\d(?:\.\d+)?\s*% (?:confidence|interval|CI)\b", re.I)
_QUOTED = re.compile(r"[\"\u201c]([^\"\u201c\u201d]+)[\"\u201d]")
#: Words that compare, beside SCIMAP Pro's own.
_COMPARES = frozenset({"fewer", "rarer", "commoner", "larger", "smaller", "closer", "farther", "than", "against",
                       "twice", "half", "times", "rare", "gone", "absent"})
#: The group words that name an arm of a study. The rest ("group", "outcome") name none by themselves.
_ARMS = frozenset(w for w in _sentences.GROUP_WORDS
                  if w.startswith(("respond", "nonrespond", "treated", "untreated", "control", "arm")))


def split(text) -> list:
    """An answer in sentences, each with the citation that follows it. Tables, headings and code are left out."""
    out = []
    for block in re.split(r"\n+", str(text or "")):
        block = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", "", block).replace("**", "").strip()
        if not block or block.startswith(("|", "#", "```")):
            continue
        held = []
        for part in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\[\"\u201c(])", block):
            only_cites = not _SOURCE.sub("", _CITE.sub("", part)).strip(" .[],;")
            short = held and re.search(r"\b(?:e\.g|i\.e|vs|al|ca|approx|Fig|no)\.$", held[-1])
            if held and (only_cites or short):
                held[-1] = f"{held[-1]} {part}"
            else:
                held.append(part)
        out += held
    return out


def steps_in(sentence) -> list:
    """The steps a sentence cites, by number."""
    found = []
    for run in re.findall(r"\[steps? ([\d,\s\u2013and-]+)\]", sentence, re.I):
        for a, b in re.findall(r"(\d+)(?:\s*[\u2013-]\s*(\d+))?", run):
            found += range(int(a), min(int(b or a), int(a) + 50) + 1)
    return list(dict.fromkeys(found))


def _bare(sentence) -> str:
    return _SOURCE.sub("", _CITE.sub("", sentence))


def stated(sentence) -> list:
    """The numbers a sentence states as measured: `(value, decimals, percent, written, rough, ratio)`."""
    bare = _CONFIDENCE.sub("", _NAME.sub(lambda m: " " * len(m.group(0)), _bare(sentence)))
    out, at = [], 0
    for value, decimals, percent, written in _sentences.numbersIn(bare):
        at = bare.find(written, at)
        before, after = bare[:at], bare[at + len(written.rstrip("% ")):]
        at += len(written)
        if not _BOUND.search(before):
            out.append((value, decimals, percent, written, bool(_ROUGH.search(before)), bool(_RATIO.match(after))))
    return out


def _near(value, decimals, held, rough) -> bool:
    margin = max(0.5 * 10 ** -decimals + 1e-9, abs(value) * (0.12 if rough else 0))
    at = bisect_left(held, value - margin)
    return at < len(held) and held[at] <= value + margin


def _sorted(values) -> list:
    return sorted({round(abs(float(v)), 12) for v in values or ()
                   if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v})


def _held(one, held, ratios) -> bool:
    value, decimals, percent, _written, rough, ratio = one
    return (_near(value, decimals, held, rough) or (percent and _near(value / 100, decimals + 2, held, rough))
            or (ratio and _near(value, decimals, ratios, rough)))


def _compares(sentence, terms) -> bool:
    """Whether it sets groups of samples against each other. "The largest group of cells" does not."""
    from .._scimappro import _scope

    words = set(re.findall(r"[a-z0-9]+", _CITE.sub("", sentence).lower().replace("-", " ")))
    named = words & (_ARMS | set(terms))
    return bool(named) and bool((words - named) & ((_scope.COMPARISON - _sentences.GROUP_WORDS) | _COMPARES))


def _states(sentence) -> bool:
    """Whether a sentence states a result: not a reading, an assumption, known biology, a next step or a question."""
    return not (sentence.rstrip().endswith("?") or _SOURCE.search(sentence)
                or any(rule.search(sentence) for rule in (_ASSUMED, _KNOWN, _READING, _NEXT)))


def _and(items) -> str:
    said = [str(i) for i in items]
    return " and ".join([", ".join(said[:-1]), said[-1]]) if len(said) > 1 else "".join(said)


def before_showing(answer_text, sources: dict, numbers, *, terms=frozenset(), known=()) -> dict:
    """`{ok, doubts, retry_hint}` for an answer nobody has seen yet.

    `sources`: what it may cite. A step by its number: `{name, tested, between, few}` (whether it tested anything,
    whether between samples, whether too few samples stood behind it), with `ratios` (numbers a writer may work out
    from its table) when the host has them. A paper or page by its `src_` id, as the search returned it. Every source
    the study's searches returned belongs here, since one that is missing is taken for invented.
    `numbers`: `{step number: the numbers it holds}`, or one list when they are not kept apart.
    `terms`: the words that name this study's groups. `known`: numbers the writer was given about the data, which need
    no citation."""
    sources = {str(k): (v or {}) for k, v in (sources or {}).items()}
    apart = {str(k): _sorted(v) for k, v in numbers.items()} if isinstance(numbers, dict) else None
    pooled = None if apart is not None else _sorted(numbers)
    known = _sorted(known)
    terms = frozenset(str(t).lower() for t in terms or ())
    parts = split(answer_text)
    everywhere = list(dict.fromkeys(n for p in parts for n in steps_in(p)))
    limited = bool(_LIMIT.search(str(answer_text or "")))
    doubts = []
    for sentence in parts:
        def doubt(rule, why, sentence=sentence):
            doubts.append({"text": _bare(sentence).strip()[:300], "rule": rule, "why": why})

        cited = list(dict.fromkeys(_SOURCE.findall(sentence)))
        strangers = [c for c in cited if c not in sources]
        if strangers:
            doubt("source", f"No search returned {_and(strangers)}. Cite a source one returned, or say it was not "
                            "looked up.")
        elif cited:
            text = "\n".join(lookups.sourceText(sources[c]) for c in cited)
            for quote in _QUOTED.findall(sentence):
                if len(quote.split()) >= _sentences.QUOTE_WORDS and not _sentences.quoteFound(quote, text):
                    doubt("quote", f"The quoted words are not in {_and(cited)}. Quote it exactly, or drop the quote.")
                    break
        own = steps_in(sentence)
        # A sentence without a citation stands on what the answer cites elsewhere.
        behind = [str(n) for n in own if str(n) in sources] or [str(n) for n in everywhere if str(n) in sources]
        if cited or _ASSUMED.search(sentence) or _NEXT.search(sentence):
            continue
        for one in stated(sentence):
            if not behind or _near(one[0], one[1], known, one[4]):
                continue
            if any(_held(one, pooled if apart is None else apart.get(n, []), _sorted(sources[n].get("ratios")))
                   for n in behind):
                continue
            doubt("number", f"{one[3]} is not in step {_and(own or everywhere)}. Give the number the step has, or cite "
                            "the step that has it.")
            break
        if not behind or not _states(sentence):
            continue
        held = [sources[n] for n in behind]
        if _sentences.hasStatistic(sentence) and not _NOT_SIGNIFICANT.search(sentence) \
                and not any(s.get("tested") for s in held):
            doubt("statistic", "It speaks of significance, and " + (
                "too few samples stand behind that step for a test." if any(s.get("few") for s in held)
                else "the step behind it tested nothing."))
        elif not limited and _compares(sentence, terms) and not any(s.get("between") for s in held):
            doubt("comparison", "It compares groups of samples, and no step it cites tested that between samples. Say "
                                "how many patients stand behind it, or run the comparison.")
        if _sentences.isCausal(sentence) and not limited and not re.search(r"\bbecause\b", sentence, re.I):
            doubt("cause", "It says why, and a step measures only what. Say it as your reading.")
    return {"ok": not doubts, "doubts": doubts, "retry_hint": hint(doubts)}


def hint(doubts) -> str:
    """What the writer is told for its one retry; empty when there is nothing to fix."""
    if not doubts:
        return ""
    lines = [f"- \"{d['text']}\" {d['why']}" for d in list(doubts)[:MOST_DOUBTS]]
    more = len(doubts) - len(lines)
    return ("Your answer has not been shown yet. Its steps do not hold these sentences:\n" + "\n".join(lines)
            + (f"\n- and {more} more like these" if more > 0 else "")
            + "\nWrite the answer again with these fixed and the rest unchanged. Do not mention this check.")
