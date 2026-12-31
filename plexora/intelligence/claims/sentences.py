"""What a sentence about results may say, held by code against what the results recorded.

A sentence is `{kind, text, cites, sources}`, in one of four kinds that are never mixed:

    computed        a number or a pattern a result reported; it cites the result
    interpretation  what the writer reads into a computed result
    background      known biology, from outside this data; it quotes a source
    proposed        an analysis or experiment that would answer what this data cannot

Whoever wrote it, a model or a person, the rules are the same:

- a computed sentence cites a result that ran;
- a statistic cites a result that recorded its unit of replication and number of replicates;
- a comparison between groups cites a cohort test on independent units;
- a cause is not computed: a result measures what, and why is read into it;
- background cites a source a search returned, in words that source holds.

`check` says what is wrong with each sentence, worded so its writer can fix it. `settle` is the last word: what still
fails is shown as an interpretation with the reason beside it, and the unit and n of a computed sentence come from the
result's own record. `hold` does both and looks every number up.

Ported from SCIMAP Pro's `ai/_mcp/_claims.py`, without what reads a session or a plan: a host hands over the results
(`Source`), the numbers they recorded and the sources its searches returned (`lookups`). `gate` runs the same rules on
a whole answer before it is shown.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .. import lookups

KINDS = ("computed", "interpretation", "background", "proposed")
#: The kinds whose claims are about this data, and so are checked.
CHECKED = ("computed", "interpretation")

#: Words that name groups of samples rather than things inside one image.
#: A comparison word alone ("more T cells than B cells") is a description of
#: an image; beside one of these, or beside the plan's own grouping, it is a
#: claim about a cohort.
GROUP_WORDS = frozenset("""
responders responder nonresponder nonresponders treated untreated control
controls arm arms group groups condition conditions cohort cohorts survival
outcome outcomes prognostic predicts predict predictive
""".split())

_STATISTIC = re.compile(
    r"\b[pq]\s*(?:-\s*)?(?:values?)?\s*(?:[<=>≤≥]|of)\s*\d"
    r"|\b[pq]\s*-\s*values?\b|\bFDR\b|\bsignifican(?:t|tly|ce)\b",
    re.IGNORECASE)
_WORD = re.compile(r"[a-z0-9]+")
#: Words that say one thing makes another happen.
_CAUSAL = re.compile(
    r"\b(?:because|caus(?:e|es|ed|ing)|driv(?:e|es|en|ing)|due to|leads? to|led to|resulted in"
    r"|reflects?|explains?|explained by|mediat(?:e|es|ed|ing)|promot(?:e|es|ed|ing)"
    r"|suppress(?:es|ed|ing)?|induc(?:e|es|ed|ing)|trigger(?:s|ed|ing)?|responsible for)\b",
    re.IGNORECASE)
#: A number as a sentence writes it: `11,201`, `33.7`, `41.5 %`.
_NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(\s*%)?(?![\w.]*\d)")
#: What comes before a threshold (`p < 0.05`), which is not a measurement.
_THRESHOLD = re.compile(r"[<>≤≥]\s*$")
#: Whole numbers this small are counted, not measured ("two images", "n = 1").
_SMALL = 10


@dataclass
class Source:
    """One result, as a sentence may cite it."""

    id: str
    function: str
    label: str | None = None
    #: The registry's evidence tier for the function.
    tier: str | None = None
    #: What the result recorded: `unitOfReplication`, `nReplicates`, `nPerGroup`, `cohortReady`.
    evidence: dict = field(default_factory=dict)
    executionId: str | None = None

    @property
    def cohort(self):
        """Whether this result can carry a comparison between groups."""
        return self.tier == "cohort" and bool(self.evidence.get("cohortReady"))

    @property
    def unit(self):
        return self.evidence.get("unitOfReplication")

    @property
    def nReplicates(self):
        return self.evidence.get("nReplicates")

    def units(self):
        """`unit: patient, n = 6 vs 6`, or `None` when nothing was recorded."""
        if not self.unit:
            return None
        perGroup = self.evidence.get("nPerGroup")
        if isinstance(perGroup, dict) and perGroup:
            n = " vs ".join(str(value) for value in perGroup.values())
        elif self.nReplicates is not None:
            n = str(self.nReplicates)
        else:
            n = "not recorded"
        return f"unit: {self.unit}, n = {n}"

    def asDict(self):
        return {"id": self.id, "function": self.function, "label": self.label,
                "tier": self.tier, "cohort": self.cohort, "units": self.units(),
                "execution_id": self.executionId}


def _words(text):
    return set(_WORD.findall(str(text).lower().replace("-", " ")))


def isComparison(text, terms=frozenset()):
    """Whether a sentence compares groups of samples."""
    from .._scimappro import _scope

    words = _words(text)
    return bool(words & _scope.COMPARISON) and bool(words & (GROUP_WORDS | set(terms)))


def hasStatistic(text):
    return bool(_STATISTIC.search(str(text)))


def isCausal(text):
    """Whether a sentence says one thing makes another happen."""
    return bool(_CAUSAL.search(str(text)))


#: The fewest words a quote from a source has (shorter matches anything).
QUOTE_WORDS = 4


def _normal(text) -> str:
    """Lower case, hyphens inside a word and at a line's end dropped, other punctuation a space."""
    text = re.sub(r"(?<=\w)[-\u00ad\u2010\u2011]\s*\n\s*(?=\w)", "", str(text or ""))
    text = re.sub(r"(?<=\w)[-\u00ad\u2010\u2011](?=\w)", "", text)
    return " ".join(re.sub(r"[^\w]+", " ", text.lower()).split())


def quoteFound(quote, text) -> bool:
    """Whether `quote` is in `text`, whatever their case, spacing, punctuation and
    hyphens ("T-cells", "T cells"); an ellipsis may join parts that come in order."""
    haystack = _normal(text).replace(" ", "")
    at = 0
    for part in re.split(r"\.\.\.|\u2026", str(quote or "")):
        part = _normal(part).replace(" ", "")
        if not part:
            continue
        found = haystack.find(part, at)
        if found < 0:
            return False
        at = found + len(part)
    return at > 0


def check(sentences, found, *, terms=frozenset(), sources=None):
    """What is wrong with each sentence: `[{sentence, rule, message}]`.

    `found` is `{id: Source}`. `sources`, when given, is `{id: source}` as a
    lookup returned it, and each sentence may carry `sources: [{id, quote}]`. An empty list means every sentence may
    stand as written.
    """
    problems = []
    for index, sentence in enumerate(sentences):
        def problem(rule, message, index=index):
            problems.append({"sentence": index, "rule": rule, "message": message})

        kind = sentence.get("kind")
        text = str(sentence.get("text") or "")
        cites = [str(item) for item in sentence.get("cites") or ()]
        sourced = list(sentence.get("sources") or ()) if sources is not None else []
        if kind not in KINDS:
            problem("kind", f"kind must be one of {list(KINDS)}, not {kind!r}.")
            continue
        unknown = [item for item in cites if item not in found]
        if unknown:
            problem("unknown_citation",
                    f"cites {unknown}, which no finished step of this plan wrote. "
                    f"Cite one of {sorted(found)}.")
        strangers = [item["id"] for item in sourced if item["id"] not in sources]
        if strangers:
            problem("unknown_citation",
                    f"cites {strangers}, which no search, lookup or fetch in this session returned. "
                    "Cite an id one returned, or look it up first.")
        known = [item for item in sourced if item["id"] in sources]
        for item in known:
            if item.get("quote") and len(_normal(item["quote"]).split()) >= QUOTE_WORDS \
                    and not quoteFound(item["quote"], lookups.sourceText(sources[item["id"]])):
                problem("quote_not_in_source",
                        f"the words quoted from {item['id']} are not in what that source returned (its "
                        "title, snippet and the text read_source gave). Quote it exactly, read it first, or "
                        "drop the claim.")
        if kind == "background" and sources is not None and not strangers:
            if not known:
                problem("background_unsourced",
                        "background is looked up, not recalled: cite the source a search returned, as "
                        "{id, quote}, or say it was not looked up.")
            elif not any(item.get("quote") and len(_normal(item["quote"]).split()) >= QUOTE_WORDS
                         for item in known):
                problem("citation_unquoted",
                        f"it cites {[item['id'] for item in known]} but quotes nothing from them: add the "
                        f"source's own words (at least {QUOTE_WORDS}) that bear the sentence out.")
        cited = [found[item] for item in cites if item in found]
        if kind == "computed" and not cited:
            problem("uncited",
                    "a computed sentence states what a run reported, so it cites the "
                    "step that reported it. Cite one, or make it an interpretation.")
        if kind not in CHECKED:
            continue
        if hasStatistic(text) and not any(item.unit and item.nReplicates is not None
                                          for item in cited):
            problem("statistic_without_unit",
                    "it reports a statistic, and none of the results it cites recorded "
                    "its unit of replication and number of replicates. Cite the result "
                    "the statistic came from, or leave the statistic out.")
        if isComparison(text, terms) and not any(item.cohort for item in cited):
            problem("comparison_without_cohort_evidence",
                    "it compares groups of samples, and none of the results it cites is "
                    "a cohort test on independent units. Cite one, or describe what each "
                    "sample shows without comparing the groups.")
        if kind == "computed" and isCausal(text):
            problem("cause_as_computed",
                    "it states a cause, and a run measures what it measured, not why. Say "
                    "what was measured, or make the cause an interpretation.")
    return problems


#: What `settle` writes beside a sentence that still fails a rule.
CAVEATS = {
    "uncited": "No result of this plan is cited for it.",
    "unknown_citation": "It cited a result this plan did not produce.",
    "statistic_without_unit": ("The unit of replication behind this statistic was not "
                               "recorded, so it cannot be checked."),
    "comparison_without_cohort_evidence": ("No test across independent samples in this "
                                           "plan supports this comparison."),
    "kind": "It was not labelled as computed, interpretation, background or proposed.",
    "cause_as_computed": "A run measures an association; the cause is read into it.",
    "background_unsourced": "Not looked up: no source from this session's searches.",
    "citation_unquoted": "Cites a source but quotes nothing from it.",
    "quote_not_in_source": "The quoted words are not in what the source returned.",
}
#: Said beside a sentence that rests on a weaker source (never a fault in the sentence).
SOURCE_CAVEATS = {"web": "A web page, not a peer-reviewed source.", "preprint": "A preprint, not peer reviewed."}


def settle(sentences, found, *, terms=frozenset(), sources=None):
    """The report as it will be shown: each sentence with its final kind.

    A sentence that passes keeps its kind, and a computed one gains the unit
    and n of what it cites. One that fails is moved to `interpretation`, its
    citations cut to what exists, and the reason written beside it. Nothing
    is dropped: a reader sees what was claimed and why it is not stated as
    fact.
    """
    problems = check(sentences, found, terms=terms, sources=sources)
    byIndex = {}
    for item in problems:
        byIndex.setdefault(item["sentence"], []).append(item["rule"])
    out = []
    for index, sentence in enumerate(sentences):
        rules = byIndex.get(index, [])
        kind = sentence.get("kind") if sentence.get("kind") in KINDS else "interpretation"
        cites = [str(item) for item in sentence.get("cites") or () if str(item) in found]
        entry = {"kind": kind, "text": str(sentence.get("text") or "").strip(),
                 "cites": cites, "downgraded": False, "caveats": [], "units": []}
        if rules:
            if kind == "computed":
                entry["kind"] = "interpretation"
                entry["downgraded"] = True
            entry["caveats"] = [CAVEATS[rule] for rule in dict.fromkeys(rules)]
        if entry["kind"] == "computed":
            entry["units"] = list(dict.fromkeys(
                units for units in (found[item].units() for item in cites) if units))
        out.append(entry)
    return out


def numbersIn(text):
    """`[(value, decimals, percent, as written)]` for each number a sentence
    states that could have been measured: past the small whole counts, and
    not a threshold after a comparison sign."""
    out = []
    for match in _NUMBER.finditer(str(text)):
        if _THRESHOLD.search(str(text)[:match.start()]):
            continue
        whole, fraction, percent = match.groups()
        value = float(whole.replace(",", "") + ("." + fraction if fraction else ""))
        if not fraction and not percent and value <= _SMALL:
            continue
        out.append((value, len(fraction or ""), bool(percent), match.group(0).strip()))
    return out


def isRecorded(value, decimals, percent, recorded):
    """Whether a number, as written, rounds from one of `recorded` (sorted)."""
    from bisect import bisect_left

    if not len(recorded):
        return False
    tolerance = 0.5 * 10 ** -decimals + 1e-9
    for target in (value, value / 100.0) if percent else (value,):
        scale = tolerance if target == value else tolerance / 100.0
        at = bisect_left(recorded, target - scale)
        if at < len(recorded) and recorded[at] <= target + scale:
            return True
    return False


#: What `hold` says a sentence is, from best to worst.
STATES = ("holds", "unverified", "overclaims", "unsupported")
#: The rules that leave nothing behind a sentence.
_NOTHING_BEHIND = ("uncited", "unknown_citation", "kind")
#: The rules that leave a sentence unchecked rather than wrong.
_NOT_LOOKED_UP = ("background_unsourced", "citation_unquoted")


def cited(item) -> tuple:
    """A drafted sentence's citations split: `(run refs, [{id, quote}])`."""
    runs, sourced = [], []
    for cite in item.get("cites") or ():
        if isinstance(cite, dict):
            ident = str(cite.get("id") or "")
            if ident:
                sourced.append({"id": ident, "quote": str(cite.get("quote") or "")[:600]})
        elif str(cite).startswith("src_"):
            sourced.append({"id": str(cite), "quote": ""})
        else:
            runs.append(str(cite))
    return runs, sourced


def hold(drafted, found, *, terms=frozenset(), sources=None, recorded=None, stale=()) -> dict:
    """Drafted sentences (`{text, cites, kind}`, `kind` computed when absent) held against the results they cite.

    `found`: `{id: Source}` of the results that ran. `sources`: `{id: source}` the searches returned. `recorded(ids)`:
    the sorted numbers those results recorded; without it no number is looked up. `stale`: the ids of results that no
    longer match what they read. Each comes back with its `state`: `holds`; `unverified`, a number in it is in no
    result it cites; `overclaims`, a rule fails or its evidence is stale; `unsupported`, nothing it cites ran."""
    sources = dict(sources or {})
    items = []
    for item in drafted:
        item = item if isinstance(item, dict) else {"text": str(item)}
        runs, sourced = cited(item)
        items.append({"kind": item.get("kind") or "computed", "text": str(item.get("text") or ""), "cites": runs,
                      "sources": sourced})
    problems = check(items, found, terms=terms, sources=sources)
    settled = settle(items, found, terms=terms, sources=sources)
    out = []
    for index, (item, entry) in enumerate(zip(items, settled)):
        mine = [{"rule": p["rule"], "message": p["message"]} for p in problems if p["sentence"] == index]
        ran = [ref for ref in item["cites"] if ref in found]
        old = [ref for ref in ran if ref in set(stale)]
        held = [(cite, sources[cite["id"]]) for cite in item["sources"] if cite["id"] in sources]
        numbers = None
        if item["kind"] in CHECKED and ran and recorded is not None:
            numbers = recorded(ran)
        elif item["kind"] == "background" and held:
            numbers = sorted({value for _cite, source in held for value, *_ in numbersIn(lookups.sourceText(source))})
        unverified = [] if numbers is None else [
            written for value, decimals, percent, written in numbersIn(item["text"])
            if not isRecorded(value, decimals, percent, numbers)]
        rules = [p["rule"] for p in mine]
        if any(rule in _NOTHING_BEHIND for rule in rules):
            state = "unsupported"
        elif any(rule not in _NOT_LOOKED_UP for rule in rules) or old:
            state = "overclaims"
        elif rules or unverified:
            state = "unverified"
        else:
            state = "holds"
        caveats = list(entry["caveats"])
        if any(source.get("kind") == "web" for _cite, source in held):
            caveats.append(SOURCE_CAVEATS["web"])
        if any(source.get("preprint") for _cite, source in held):
            caveats.append(SOURCE_CAVEATS["preprint"])
        out.append({"text": entry["text"], "state": state, "kind": entry["kind"], "downgraded": entry["downgraded"],
                    "problems": mine, "caveats": caveats, "units": entry["units"], "unverified_numbers": unverified,
                    "stale": old, "sources": [{"id": cite["id"], "quote_found": bool(cite["quote"]) and quoteFound(
                        cite["quote"], lookups.sourceText(source))} for cite, source in held]})
    return {"sentences": out, "counts": {state: sum(o["state"] == state for o in out) for state in STATES}}
