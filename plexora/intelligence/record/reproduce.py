"""A script that reproduces each verdict with SCIMAP Pro alone.

    script(verdicts, title=..., program=...)   the script's text
    entry(...)                                 one verdict, in the form `script` takes

A verdict is the word a declared test earned: SCIMAP Pro judged the row the test
named (`scimappro.evidence.verdict.judge`, after `familyAdjust` over the
question's family), and the host may then hold it back for a reason of design it
checked itself (groups that line up with batches, too few patients). The script
does the same, in the same order, and prints one line per verdict:

    <hypothesis id>  <word>  recomputed | as read  <the hypothesis>

`program` is the host's own export of the steps (the notebook's script): when it
is given, the steps run first and each verdict's row is read again from the
result they leave (`rerun`: the data variable and the result's label), with
`scimappro.evidence.findings.readout`. A row that is found must give the effect
and adjusted p the record holds, to the digits the record kept; one that is not found (a result the readout
cannot read) is judged from the numbers as the host read them, and the line
says "as read". The script exits 1 when a word differs from the record's or a
recomputed number differs from the one recorded, so it is a check as well as a
record.

Nothing here imports SCIMAP Pro: the script is text, and it is the script that
imports it.
"""

from __future__ import annotations

import datetime as _dt
import json

from .verdicts import HELD, JUDGED  # the rules the record's verdicts were settled by, written into the script

#: How close a recomputed number must be to the recorded one.
TOLERANCE = 1e-6


def entry(*, id, question, text, row, sign, family, q_family, word, populations,  # noqa: A002 -- the record's word
          supposed=False, held=None, seen=False, outdated=False, rerun=None, same=False) -> dict:
    """One verdict as `script` takes it.

    `row`: the tested row as the host read it (`unit`, `effect`, `p`, `q`, `lo`, `hi`, `n`, `smallest`, `test`,
    `label`). `sign`: 1 when the hypothesis expects more, -1 less. `family`: how many hypotheses of the question were
    corrected together; `q_family`: the p of each of them, `{id: p}`. `word`: the host's verdict, which the script
    must reproduce. `held`: the design reason the host held it back for, or None. `rerun`: `{data, label, feature}`
    where the steps leave the result, or None. `same`: the hypothesis supposes no difference, so one that passes is
    against it."""
    keep = ("unit", "effect", "p", "q", "lo", "hi", "n", "smallest", "test", "label")
    return {"id": str(id), "question": str(question), "text": str(text), "word": str(word),
            "row": {k: row.get(k) for k in keep if row.get(k) is not None}, "populations": populations,
            "expect": "enriched" if sign > 0 else "depleted", "family": int(family),
            "q_family": {str(k): v for k, v in (q_family or {}).items()}, "supposed": bool(supposed),
            "held": held, "seen": bool(seen), "outdated": bool(outdated), "rerun": dict(rerun) if rerun else None,
            **({"same": True} if same else {})}


_RUNNER = '''
# -- the verdicts ---------------------------------------------------------------------------------------------

import json as _json
import math as _math
import sys as _sys

from scimappro import evidence as _evidence

VERDICTS = _json.loads(r"""__VERDICTS__""")
JUDGED = __JUDGED__
HELD = __HELD__
TOLERANCE = __TOLERANCE__


def _close(a, b):
    """Whether recomputed `a` is the recorded `b`: equal, or within half a unit of the last digit `b` was kept to
    (the notebook keeps three significant digits)."""
    if a is None or b is None:
        return a is None and b is None
    a, b = float(a), float(b)
    if _math.isclose(a, b, rel_tol=TOLERANCE, abs_tol=TOLERANCE):
        return True
    import decimal

    kept = decimal.Decimal(repr(b)).as_tuple().exponent
    return isinstance(kept, int) and abs(a - b) <= 0.5 * 10 ** kept + TOLERANCE


def _recomputed(entry):
    """`(effect, q)` read again from the result the steps above left, or None when it cannot be read."""
    spec = entry.get("rerun") or {}
    data = globals().get(spec.get("data") or "adata")
    if data is None or not spec.get("label"):
        return None
    frame = (getattr(data, "uns", None) or {}).get(spec["label"])
    if frame is None or not hasattr(frame, "columns"):
        return None
    return _evidence.findings.readout(frame, spec.get("feature") or entry["row"].get("label"))


def _word(entry, q_family):
    row = entry["row"]
    judged = _evidence.verdict.judge(
        {"unit": row.get("unit"), "mode": "test"}, entry["populations"], entry["expect"],
        family_size=entry["family"], q_family=q_family,
        cohort={"n": row.get("smallest") or row.get("n") or 0, "effect": row.get("effect"), "p": row.get("p"),
                "q_table": row.get("q"), "ci_low": row.get("lo"), "ci_high": row.get("hi"), "test": row.get("test") or ""})
    word = JUDGED.get(judged["status"], "unsettled")
    if entry.get("same") and word == "supported":
        word = "against"  # no difference was supposed, and one passed
    if word in ("supported", "against") and entry.get("held"):
        word = HELD.get(entry["held"], word)
    if entry.get("seen"):
        word = "seen_first"
    if entry.get("outdated"):
        word = "outdated"
    return word


def main():
    wrong = 0
    families = {}
    for entry in VERDICTS:
        families.setdefault(entry["question"], {})[entry["id"]] = entry["row"].get("p")
    adjusted = {}
    for held in families.values():
        adjusted.update(_evidence.verdict.familyAdjust(held))
    for entry in VERDICTS:
        q_family = adjusted.get(entry["id"])
        if entry.get("supposed") and entry["row"].get("q") is not None:
            q_family = entry["row"]["q"]
        how = "as read"
        again = _recomputed(entry)
        if again is not None:
            effect, q = again
            recorded_q = entry["row"].get("q") if entry["row"].get("q") is not None else entry["row"].get("p")
            if _close(effect, entry["row"].get("effect")) and _close(q, recorded_q):
                how = "recomputed"
            else:
                how = f"recomputed, differs (effect {effect}, adjusted p {q})"
                wrong += 1
        word = _word(entry, q_family)
        if word != entry["word"]:
            how += f"; the record says {entry['word']}"
            wrong += 1
        print(f"{entry['id']}\\t{word}\\t{how}\\t{entry['text']}")
    print(f"{len(VERDICTS) - wrong} of {len(VERDICTS)} verdicts reproduced" if wrong else
          f"all {len(VERDICTS)} verdicts reproduced")
    return 1 if wrong else 0


if __name__ == "__main__":
    _sys.exit(main())
'''


def script(verdicts, *, title: str = "Study", program: str | None = None, left_out=()) -> str:
    """The script's text. `verdicts`: `entry` dicts. `program`: the steps as SCIMAP Pro code, run first.
    `left_out`: `(hypothesis, why)` of the hypotheses with no verdict to reproduce, named in the header."""
    verdicts = list(verdicts)
    when = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")
    head = [f"{title}: each verdict reproduced with SCIMAP Pro alone.", "",
            f"Exported from Plexora on {when}. Run it with Python where `scimappro` is installed: it prints one line",
            "per verdict and exits 1 when a verdict or a recomputed number differs from the record."]
    if program:
        head += ["", "The notebook's steps run first; each verdict's row is then read again from their result."]
    else:
        head += ["", "Without the steps, each verdict is judged from the numbers as the notebook read them."]
    if left_out:
        head += ["", "No verdict to reproduce:"] + [f"  {text} ({why})" for text, why in left_out]
    doc = '"""' + "\n".join(line.replace('"""', "'''") for line in head) + '\n"""\n'
    body = (program.split('"""', 2)[2].lstrip("\n") if program and program.startswith('"""') else program) or ""
    runner = (_RUNNER.replace("__VERDICTS__", json.dumps(verdicts, indent=1, default=str).replace('"""', '\\"\\"\\"'))
              .replace("__JUDGED__", repr(JUDGED)).replace("__HELD__", repr(HELD))
              .replace("__TOLERANCE__", repr(TOLERANCE)))
    return doc + ("\n" + body.rstrip() + "\n" if body else "") + runner


__all__ = ["HELD", "JUDGED", "entry", "script"]
