"""The words a finding is shown with, in one place, for the page, the assistant and the study's other notebooks.

A hypothesis carries one of seven words, each with a meaning a person can hold it to (`MEANS`):

    supported    holds in patients from more than one cohort
    one_cohort   tested across patients, not yet repeated in others
    weak         points that way, but not enough
    mixed        results disagree
    against      a test that could have shown it did not
    too_little   the data cannot say, for example fewer than 3 patients in an arm
    untested     no step has looked at it

Two sources are joined, and the careful one wins. The notebook works out each declared test from its steps as they are
now (questions.py). The study's record (SCIMAP Pro's `_inquiry`) knows what other notebooks and cohorts found, which
explanations still stand, and which patients were counted twice. Only the record can say "Supported", and it can take a
notebook's own "supported" down to weak or mixed; it never raises a test that did not hold.

What a step is doing (running, failed, out of date) is said in its place: those are states of the work, not findings.
"""

from __future__ import annotations

#: id -> (word, tone). Tones: good, bad, plain, warn, run.
SHOWN = {
    "supported": ("Supported", "good"), "one_cohort": ("Supported in one cohort", "good"), "weak": ("Weak", "plain"),
    "mixed": ("Mixed", "plain"), "against": ("Against", "bad"), "too_little": ("Too little data", "plain"),
    "untested": ("Not tested", "plain"),
    "running": ("Testing now", "run"), "outdated": ("Out of date", "warn"), "failed": ("Did not run", "warn"),
    "gone": ("Step removed", "warn"), "rejected": ("Rejected", "plain"),
}
MEANS = {
    "supported": "Holds in patients from more than one cohort", "one_cohort": "Tested across patients, not yet repeated in others",
    "weak": "Points that way, but not enough", "mixed": "Results disagree",
    "against": "A test that could have shown it did not",
    "too_little": "The data cannot say, for example with fewer than 3 patients in an arm",
    "untested": "No step has looked at it", "rejected": "Set aside by a person",
}
#: What the data says, as opposed to what a step is doing.
FINDINGS = ("supported", "one_cohort", "weak", "mixed", "against", "too_little", "untested")
#: Strongest first: a question reads as the strongest of its main hypotheses.
ORDER = ("supported", "one_cohort", "mixed", "weak", "against", "too_little", "untested")
#: How a sentence came to be, said after it.
KINDS = {"observed": "Observed", "tested": "Tested", "reading": "Reading", "assumed": "Assumed", "known": "Known"}
#: Reasons of the record that keep a claim at weak, and how each is said.
CAPS = {"assumption_open": "something that could explain it away is still open",
        "rival_standing": "another explanation has not been ruled out",
        "premise_untested": "something it rests on is not established",
        "premise_undermined": "something it rests on did not hold",
        "unit_mismatch": "it was counted in something other than patients"}
#: A result this close to the line, going the way it was said to go, points that way.
NEAR_Q, NEAR_P = .1, .05


def _names(reasons) -> set:
    return {str(r).partition(":")[0] for r in reasons or ()}


def near(verdict) -> bool:
    """Whether a test that did not settle a hypothesis still points its way."""
    row = verdict.get("row") or {}
    if (row.get("effect") or 0) * (verdict.get("sign") or 0) <= 0:
        return False
    q, p = verdict.get("q"), row.get("p")
    return (q is not None and q <= NEAR_Q) or (p is not None and p <= NEAR_P)


def of(verdict, record=None, *, held=False, trend=0) -> str:
    """The word's id for one hypothesis: `verdict` from questions.py, `record` the study's assessment of it
    (`{status, reasons}`) or None, `held` whether an objection to it is open, `trend` questions._leans."""
    status = verdict["status"]
    if status in ("running", "outdated", "failed", "gone"):
        return status
    if status in ("untested", "seen_first"):
        return "untested"
    said, reasons = (record or {}).get("status"), _names((record or {}).get("reasons"))
    if status == "too_few":
        return "too_little"
    if status == "against":
        return "mixed" if said in ("mixed", "supported") else "against"
    if status == "unsettled":
        if (verdict.get("short") or [None])[0] == "design":
            return "too_little"  # however large: the groups cannot be told from their batches
        return "weak" if trend > 0 or near(verdict) else "too_little"
    if said in ("mixed", "contradicted"):
        return "mixed"
    if held or reasons & set(CAPS):
        return "weak"
    return "supported" if said == "supported" and "independent_replication" in reasons else "one_cohort"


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
    word = "adjusted p" if (verdict.get("family") or 1) > 1 or verdict.get("whole") else "p"
    if shown == "supported":
        return "It holds in patients from more than one cohort."
    if shown == "one_cohort":
        return "It was tested across samples and holds. No other cohort has repeated it."
    if shown == "against":
        return "A test that could have shown it went the other way."
    if shown == "mixed":
        return "Results disagree."
    if shown == "weak":
        caps = [CAPS[r] for r in CAPS if r in reasons]
        if held and CAPS["assumption_open"] not in caps:
            caps.insert(0, CAPS["assumption_open"])
        if verdict["status"] == "supported" and caps:
            text = " and ".join(caps[:2])
            return f"The test holds, but {text}."
        if verdict["status"] == "unsettled" and q is not None and q > .05:
            return f"It points that way, but the {word} is {q:.2g}, above 0.05, and this is one cohort."
        return "It points that way, but there is not enough behind it."
    if shown == "too_little":
        if verdict["status"] == "too_few":
            return "Too few samples to test it."
        if (verdict.get("short") or [None])[0] == "design":
            return verdict["short"][1]
        return "Tested, and the result settles neither side. That is not evidence of no effect."
    if shown == "untested":
        if verdict["status"] == "seen_first":
            return "It was seen before a test was declared, so the same samples cannot test it."
        return "No step has looked at it."
    return ""


def of_record(status, reasons=()) -> str:
    """The word for a claim known only from the record (another notebook's)."""
    return {"supported": "supported" if "independent_replication" in _names(reasons) else "one_cohort",
            "contradicted": "against", "mixed": "mixed", "insufficient": "too_little",
            "weak": "one_cohort" if "single_group" in _names(reasons) and not _names(reasons) & set(CAPS) else "weak",
            }.get(status, "untested")


def badge(shown) -> dict:
    word, tone = SHOWN[shown]
    return {"shown": shown, "word": word, "tone": tone}
