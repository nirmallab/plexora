"""Whether a comparison of two groups goes the same way inside each part of the samples: each cohort, site or sex.

Closer with treatment in one cohort and farther in the other gives no difference when the two are put together, and
"no difference" is then the wrong answer. A hypothesis about two groups is read again here (questions.py) with the
values its test was made on: the per-sample table Compare groups keeps beside its result (`uns[<label>_samples]`), split
by each sample column that both groups are in. SCIMAP Pro's `turnsRound` says what chance would give.

Nothing is said of a comparison whose test is already split (Within each), paired, or of three groups or more.
"""

from __future__ import annotations

import collections
import hashlib
import json
import logging
import re
import threading

log = logging.getLogger("plexora.scimap.strata")

#: The parts a column may have, and the samples of each group a part needs to be read at all.
MOST_PARTS, LEAST = 4, 2
ALPHA = .05
#: What going the expected way is called, and the other way.
WAYS = {"more": ("more", "less"), "less": ("less", "more"), "higher": ("higher", "lower"), "lower": ("lower", "higher"),
        "closer_together": ("closer", "farther"), "farther_apart": ("farther", "closer")}
_COHORT = re.compile(r"^cohorts?$", re.I)
_KEPT, _MOST_KEPT, _LOCK = collections.OrderedDict(), 256, threading.Lock()


def of(notebook_id, cell, declared, row, sign=1) -> dict | None:
    """`{column, levels: {level: {effect, n: {group: n}}}, p, columns_checked, text}` when the judged `row` of `cell`
    goes one way in one part of the samples and the other way in another, more than chance would give; else None.
    `sign`: what the row's effect is multiplied by for more than 0 to be the expected way. Never raises."""
    try:
        return _of(notebook_id, cell, declared, row, sign)
    except Exception:  # noqa: BLE001 -- judged without it
        log.warning("the parts of %s were not looked at", (cell or {}).get("id"), exc_info=True)
        return None


def _of(notebook_id, cell, declared, row, sign):
    from plexora.plugins.scimap.server import notebooks, questions, store, tools

    run = notebooks._shown_run(cell) or {}  # noqa: SLF001
    if cell.get("tool") != "compare" or not run.get("run_id") or not row.get("of"):
        return None
    if not declared.get("between"):  # declared as a Compare groups step of its own: its groups are in its settings
        declared = {**declared, "between": {"by": ((run.get("effective") or {}).get("kwargs") or {}).get("groupBy")}}
    by = str(declared["between"].get("by") or "")
    document = store.load(notebook_id)
    rows = tools._sample_rows(document)  # noqa: SLF001
    said = json.dumps([rows, row["label"], row["of"], sign, declared.get("expect"), declared.get("group"), by],
                      sort_keys=True, default=str)
    key = (notebook_id, cell["id"], run["run_id"], run.get("finished_at"), hashlib.sha1(said.encode()).hexdigest())
    with _LOCK:
        if key in _KEPT:
            _KEPT.move_to_end(key)
            return _KEPT[key]
    stored = _stored(notebook_id, key)
    if stored is not _MISSING:
        found = stored
    else:
        found = None
        if columns(rows, by) and not questions._patients(notebook_id, declared, row):  # noqa: SLF001
            held = _tested(notebooks.work_for(document, cell["id"]), run.get("effective") or {}, row["label"], by)
            if held:
                found = _split(held, rows, by, declared, row["of"], sign)
        _store(notebook_id, key, found)
    with _LOCK:
        _KEPT[key] = found
        while len(_KEPT) > _MOST_KEPT:
            _KEPT.popitem(last=False)
    return found


#: Kept with the notebook too (`store` meta), so after a restart the word reads with the check at once.
META_KEY, _MISSING = "strata", object()


def _named(key) -> str:
    return hashlib.sha1(json.dumps(list(key), default=str).encode()).hexdigest()[:20]


def _stored(notebook_id, key):
    from plexora.plugins.scimap.server import store

    try:
        held = store.get_meta(notebook_id, META_KEY, None) or {}
    except Exception:  # noqa: BLE001 -- worked out again
        return _MISSING
    return held[_named(key)] if _named(key) in held else _MISSING


def _store(notebook_id, key, found) -> None:
    from plexora.plugins.scimap.server import store

    def keep(held):
        held = dict(held or {})
        held.pop(_named(key), None)
        held[_named(key)] = found
        return dict(list(held.items())[-_MOST_KEPT:])

    try:
        store.update_meta(notebook_id, META_KEY, keep, None)
    except Exception:  # noqa: BLE001 -- kept in memory only
        log.warning("the parts of %s were not kept with the notebook", notebook_id, exc_info=True)


def _tested(work, effective, label, by) -> dict | None:
    """What the test of one row was made on: `{values: {sample: value}, groups, unit}`, `unit` the column a sample is a
    value of (None for an image). None where the test was split, paired, or not of two groups."""
    from plexora.plugins.scimap.server import headlines, resultpairs, results, working

    name = effective.get("label")
    with working.read_turn(work["path"]):
        try:
            params = results._uns_dict(work["path"], f"{name}_params")  # noqa: SLF001
            frame = results._samples_frame(work["path"], name)  # noqa: SLF001
        except KeyError:
            return None
    groups = [str(g) for g in (params.get("groups") if params.get("groups") is not None else ())]
    if str(params.get("groupBy")) != by or len(groups) != 2 or params.get("pairBy") or params.get("strataBy"):
        return None
    pairs = results._result_pairs(effective, work) if params.get("what") == "result" else None  # noqa: SLF001

    def shown(column):
        """A column of the table as the result's rows name it (`results.compare_summary`)."""
        said = resultpairs.name(column, pairs) if pairs else str(column)
        return headlines.without_place(said, params).replace("/", "|")

    here = [c for c in frame.columns if str(c) != "nCells" and shown(c) == label.replace("/", "|")]
    if len(here) != 1:
        return None
    unit = str(params.get("replicateBy") or "")
    return {"values": {str(i): v for i, v in frame[here[0]].items()}, "groups": groups,
            "unit": None if unit == str(work.get("image_column") or "imageid") else unit}


def per_unit(rows, unit) -> dict:
    """`{sample: {column: value}}` with a sample counted as the test counted it: a patient's row holds what all of the
    patient's images agree on."""
    if not unit:
        return {str(i): r or {} for i, r in (rows or {}).items()}
    out: dict = {}
    for row in (rows or {}).values():
        who = str((row or {}).get(unit) or "")
        if who:
            held = out.setdefault(who, dict(row))
            for column in [c for c in held if str(held[c]) != str(row.get(c))]:
                held[column] = None
    return out


def columns(rows, by) -> dict:
    """The sample columns a comparison by `by` can be split on, `{column: {sample: level}}`: 2 to 4 levels, at least
    two of them with two samples in each group, not naming the patient, and each way of splitting the samples once."""
    from plexora.plugins.scimap.server import designcheck, tools

    held = designcheck._columns(rows)  # noqa: SLF001
    group, out, seen = held.get(by) or {}, {}, set()
    # A cohort is what a reader looks for: it is named before another column with the same split.
    for column in sorted(held, key=lambda c: not _COHORT.match(c)):
        level = {s: v for s, v in held[column].items() if s in group}
        if column == by or tools._UNIT_NAME.search(column) or not 2 <= len(set(level.values())) <= MOST_PARTS:  # noqa: SLF001
            continue
        counts = collections.Counter((v, group[s]) for s, v in level.items())
        whole = [v for v in set(level.values()) if sum(counts[v, g] >= LEAST for g in set(group.values())) >= 2]
        split = frozenset(frozenset(s for s in level if level[s] == v) for v in set(level.values()))
        if len(whole) >= 2 and split not in seen:
            seen.add(split)
            out[column] = level
    return out


def _split(held, rows, by, declared, of, sign) -> dict | None:
    from plexora.intelligence._scimappro import verdict

    values = held["values"]
    samples = {s: r for s, r in per_unit(rows, held["unit"]).items() if s in values and str(r.get(by)) in held["groups"]}
    checked = {}
    for column, level in columns(samples, by).items():
        names = list(level)
        found = verdict.turnsRound([values[s] for s in names], [samples[s][by] for s in names], [level[s] for s in names],
                                   group=of)
        # A column whose samples are too few to show it, however clear, is no look at the data and costs the others none.
        if found and found["smallest_p"] < ALPHA:
            checked[column] = found
    turned = {c: f for c, f in checked.items() if f["turns"] and f["p"] * len(checked) < ALPHA}
    if not turned:
        return None
    column = min(turned, key=lambda c: turned[c]["p"])
    found = turned[column]
    p = min(1.0, found["p"] * len(checked))
    return {"column": column, "levels": {v: {"effect": r["effect"], "n": r["n"]} for v, r in found["levels"].items()},
            "p": p, "columns_checked": len(checked), "text": _text(column, found, p, declared, of, sign)}


def _text(column, found, p, declared, of, sign) -> str:
    """The disagreement in plain words: which way in which part, and over how many samples."""
    word = str(column).replace("_", " ")
    cohort = bool(_COHORT.match(word))
    word = "cohort" if cohort else word
    # `sign` was turned with the group: the expected way is always said of the group the hypothesis named.
    group = str(declared.get("group") or of)
    ways: dict = {}
    for level, r in found["levels"].items():
        # No direction supposed: `sign` is the way the whole row went, said of the group the effect is of.
        named = WAYS.get(declared["expect"]) or (("higher", "lower") if sign > 0 else ("lower", "higher"))
        way = named[0 if r["effect"] * sign > 0 else 1] if r["p"] <= ALPHA else None
        ways.setdefault(way, []).append((level, r))
    parts = []
    for way, held in sorted(ways.items(), key=lambda w: (w[0] is None, min(list(found["levels"]).index(v) for v, _ in w[1]))):
        there = _and([f"{_level(word, v)} ({_count(r['n'], group)})" for v, r in held])
        first = f"{way} in {group}" if way and not parts else way or "no clear difference"
        parts.append(f"{first} in {there}")
    levels = list(found["levels"])
    lead = "The cohorts disagree" if cohort else \
        f"The result turns round between {_level(word, levels[0])} and {_and(levels[1:])}"
    alone = all(r["smallest_p"] > ALPHA for r in found["levels"].values())
    return (f"{lead} (p {p:.1g}): {', '.join(parts)}. One answer for {'both' if len(levels) == 2 else 'all'} would hide that."
            + (f" Each {word if cohort else 'part'} alone is too small to test." if alone else ""))


def _level(word, level) -> str:
    return level if word.casefold() in level.casefold() else f"{word} {level}"


def _count(n, group) -> str:
    """"3 against 4", the named group first."""
    return " against ".join(str(n[g]) for g in sorted(n, key=lambda g: g != group))


def _and(items) -> str:
    return items[0] if len(items) < 2 else f"{', '.join(items[:-1])} and {items[-1]}"
