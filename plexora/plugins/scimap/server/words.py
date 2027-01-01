"""The words a finding is shown with, in one place, for the page, the assistant and the study's other notebooks.

A hypothesis carries one of eight words, each with a meaning a person can hold it to (`MEANS`):

    supported    holds in patients from more than one cohort
    one_cohort   tested across patients, not yet repeated in others
    weak         points that way, but not enough
    mixed        results disagree
    against      a test that could have shown it did not
    not_shown    a test ran and did not show it; it is not ruled out
    too_little   the data cannot say, for example fewer than 3 patients in an arm
    untested     no step has looked at it

Which word a hypothesis carries is decided once, by the engine (`plexora.intelligence.belief.shown`), from what
the study's record holds; this module only says it.

What a step is doing (running, failed, out of date) is said in its place: those are states of the work, not findings.
"""

from __future__ import annotations

#: id -> (word, tone). Tones: good, bad, plain, warn, run.
SHOWN = {
    "supported": ("Supported", "good"), "one_cohort": ("Supported in one cohort", "good"), "weak": ("Weak", "plain"),
    "mixed": ("Mixed", "plain"), "against": ("Against", "bad"), "not_shown": ("Not shown", "plain"),
    "too_little": ("Too little data", "plain"),
    "untested": ("Not tested", "plain"),
    "running": ("Testing now", "run"), "outdated": ("Out of date", "warn"), "failed": ("Did not run", "warn"),
    "gone": ("Step removed", "warn"), "rejected": ("Rejected", "plain"),
}
MEANS = {
    "supported": "Holds in patients from more than one cohort", "one_cohort": "Tested across patients, not yet repeated in others",
    "weak": "Points that way, but not enough", "mixed": "Results disagree",
    "against": "A test that could have shown it did not",
    "not_shown": "A test ran and did not show it. It is not ruled out",
    "too_little": "The data cannot say, for example with fewer than 3 patients in an arm",
    "untested": "No step has looked at it", "rejected": "Set aside by a person",
}
#: The word the Research page shows for each of them: how sure, in a word a newcomer reads. One place, and only for
#: the page: the assistant, the record and every tool's reply keep the words above. The rule that picks the word
#: (`belief.shown`) is untouched, so the ceiling is the same.
PAGE = {
    "supported": ("Solid", "good"), "one_cohort": ("Solid", "good"), "weak": ("Hint", "warn"),
    "mixed": ("Mixed", "plain"), "against": ("Opposite seen", "bad"), "not_shown": ("No difference seen", "plain"),
    "too_little": ("Too few patients", "plain"), "untested": ("Not tested", "run"),
}
#: A word that holds, with something noticed in what it rests on that nobody has judged (`noticed`): the page never
#: shows the solid word above an open doubt. The record's word is not lowered.
PAGE_MARKED = ("Hint", "warn", "Tested, with something in what it rests on still to check")
#: The same for what a step found with no hypothesis written down for it (`questions.findings`: its strength). A test
#: across the samples of one notebook is one cohort's; "nothing_clear" is a test in which nothing passed.
PAGE_OF_STRENGTH = {"tested": "one_cohort", "trend": "weak", "described": "untested", "nothing_clear": "not_shown"}
#: What each page word means, on hover, where the word of the record says more than one thing.
PAGE_MEANS = {**MEANS, "one_cohort": "Tested across this study's patients. Not yet repeated in another",
              "weak": "Points that way, but not enough to be sure",
              "untested": "No test has looked at it"}

#: The keys of a word as a page is given it: the record's, and the Research page's.
SAID = ("shown", "word", "tone", "page", "page_tone")
#: What the data says, as opposed to what a step is doing.
FINDINGS = ("supported", "one_cohort", "weak", "mixed", "against", "not_shown", "too_little", "untested")
#: The mark beside a word that holds, when something was noticed in what it rests on and nobody has judged it.
NOTICED = ("Worth checking", "warn")
#: Strongest first: a question reads as the strongest of its main hypotheses.
ORDER = ("supported", "one_cohort", "mixed", "weak", "against", "not_shown", "too_little", "untested")
#: How a sentence came to be, said after it.
KINDS = {"observed": "Observed", "tested": "Tested", "repeated": "Repeated", "reading": "Reading", "assumed": "Assumed",
         "known": "Known"}
#: Reasons of the record that keep a claim at weak, and how each is said.
CAPS = {"assumption_open": "something that could explain it away is still open",
        "rival_standing": "another explanation has not been ruled out",
        "premise_untested": "something it rests on is not established",
        "premise_undermined": "something it rests on did not hold",
        "unit_mismatch": "it was counted in something other than patients"}
def _names(reasons) -> set:
    return {str(r).partition(":")[0] for r in reasons or ()}


def question(rows) -> str:
    """A question's word from its hypotheses' (`[{shown, role}]`)."""
    main = [r["shown"] for r in rows if r["role"] == "main"] or [r["shown"] for r in rows]
    if not main:
        return "untested"
    if "running" in main:
        return "running"
    if "outdated" in main:
        return "outdated"
    return min((m for m in main if m in ORDER), key=ORDER.index, default="untested")


def why(shown, verdict, record=None, *, held=False) -> str:
    """One sentence on why a hypothesis carries its word, and not a stronger one."""
    row, reasons = verdict.get("row") or {}, _names((record or {}).get("reasons"))
    q = verdict.get("q") if verdict.get("q") is not None else row.get("p")
    family = verdict.get("family") or 1
    word = "adjusted p" if family > 1 and verdict.get("comparisons", family) > 1 or verdict.get("whole") else "p"
    if shown == "supported":
        return "It holds in patients from more than one cohort."
    if shown == "one_cohort":
        return "It was tested across samples and holds. No other cohort has repeated it."
    if shown == "against":
        if verdict.get("same"):
            return "It supposes no difference, and a test found one."
        return "A test that could have shown it went the other way."
    if shown == "mixed":
        return verdict["turns"]["text"] if verdict.get("turns") else "Results disagree."
    if shown == "weak":
        if (verdict.get("short") or [None])[0] == "same_split":
            return verdict["short"][1]
        caps = [CAPS[r] for r in CAPS if r in reasons]
        if held and CAPS["assumption_open"] not in caps:
            caps.insert(0, CAPS["assumption_open"])
        if verdict["status"] == "supported" and caps:
            text = " and ".join(caps[:2])
            return f"The test holds, but {text}."
        if verdict["status"] == "unsettled" and q is not None and q > .05:
            from plexora.plugins.scimap.server.headlines import p_text

            return f"It points that way, but the {word} is {p_text(q)}, above 0.05, and this is one cohort."
        return "It points that way, but there is not enough behind it."
    if shown == "not_shown":
        return "A test ran and did not show it. It is not ruled out."
    if shown == "too_little":
        if (verdict.get("short") or [None])[0] == "design":
            return verdict["short"][1]
        return "Too few samples to test it."
    if shown == "untested":
        if verdict["status"] == "seen_first":
            return "It was seen before a test was declared, so the same samples cannot test it."
        return "No step has looked at it."
    return ""


#: Words that say a step has looked at the statement and what it found.
_FOUND = ("supported", "one_cohort", "mixed", "weak", "against", "not_shown")


def kind(shown, verdict, record_kind=None) -> str | None:
    """The kind a hypothesis is shown with, never at odds with its word. The record's kind stands where it agrees;
    a word that says something was found is not "assumed" (the record had not caught up, or judged by another
    rule): it is observed when its row was on the page before the test was written down, else tested. Nothing
    tested is assumed."""
    if record_kind in ("known", "reading"):
        return record_kind
    if shown in _FOUND and record_kind in (None, "assumed"):
        return "observed" if (verdict or {}).get("status") == "seen_first" else "tested"
    if shown == "untested" and record_kind is None:
        return "assumed"
    return record_kind


def noticed(texts) -> dict | None:
    """The mark beside a word that holds, for what was noticed in what it rests on: numbers, which lower nothing."""
    return {"word": NOTICED[0], "tone": NOTICED[1], "text": " ".join(texts)} if texts else None


def page(shown, marked=False) -> dict:
    """The word the Research page shows: `{page, page_tone, tip}`. A state of the work (running, out of date) is
    said as it is everywhere. `marked`: something was noticed beside it (`noticed`)."""
    word, tone = PAGE.get(shown) or SHOWN[shown]
    if marked and tone == "good":
        return dict(zip(("page", "page_tone", "tip"), PAGE_MARKED))
    return {"page": word, "page_tone": tone, "tip": PAGE_MEANS.get(shown)}


def page_of_strength(strength, clear=True) -> dict:
    """The page's word for a step's finding, from how far it carries (`tested`, `trend`, `described`)."""
    shown = PAGE_OF_STRENGTH["nothing_clear" if strength == "tested" and not clear else strength]
    tip = {"trend": "Every sample goes the same way, and there are too few to test",
           "described": "Seen in the data, with no test behind it"}.get(strength, PAGE_MEANS.get(shown))
    return {"shown": shown, **page(shown), "tip": tip}


def badge(shown, marked=False) -> dict:
    """A hypothesis's word: `word` and `tone` as the record and the assistant say it, `page` and `page_tone` as the
    Research page shows it (`marked`: with something noticed beside it)."""
    word, tone = SHOWN[shown]
    return {"shown": shown, "word": word, "tone": tone, **page(shown, marked)}
