"""What is wrong with the design of the samples, said before anyone compares them.

    warnings(rows)      `[{id, level, columns, text}]`, the worst first, from `{image: {column: value}}`
    of(notebook_id)     the same for a notebook

Three things are looked for, in the sample details alone (no result is opened):

    one_patient, one_image   nothing can be compared
    lined_up                 a technical column (batch, slide, scanner, date) that goes with the groups: a difference
                             between the groups cannot be told from one between batches
    few_patients             a group with fewer than three patients

`level` is `high` (a group comparison means nothing), `medium` (it is weakened) or `low` (worth knowing, not worth
saying on the page: two descriptions of the samples that go together).
"""

from __future__ import annotations

import re

#: Patients (images, where no patient is named) a group needs before a difference can be told from one patient's.
MIN_PATIENTS = 3
#: Values a column may have and still be a grouping of the samples.
MOST_GROUPS = 8
#: Columns named for how the samples were made, not for what they are. "Site" is left out: it is as often a part of the
#: body as a hospital.
TECHNICAL = re.compile(r"batch|slide|scanner|(?:^|_)run(?:$|_|\d)|plate|chip|tma|stain(?:ing)?_?(?:day|date|lot|run)|"
                       r"(?:scan|acquisition|processing|collection)_?(?:day|date)|^date$|operator|instrument|(?:^|_)lot$",
                       re.I)
_LEVELS = ("high", "medium", "low")
MOST = 6


def _plain(column) -> str:
    return str(column).replace("_", " ").strip()


def _columns(rows) -> dict:
    out: dict = {}
    for image, row in (rows or {}).items():
        for column, value in (row or {}).items():
            text = str(value if value is not None else "").strip()
            if text and text.casefold() not in ("nan", "none"):
                out.setdefault(str(column), {})[str(image)] = text
    return out


def _sits_in(inner, outer) -> bool:
    """Whether every value of `inner` is found in one value of `outer` only."""
    held: dict = {}
    for image in inner.keys() & outer.keys():
        held.setdefault(inner[image], set()).add(outer[image])
    return bool(held) and all(len(v) == 1 for v in held.values())


def warnings(rows) -> list:
    from plexora.plugins.scimap.server import tools

    columns = _columns(rows)
    images = {str(i) for i in rows or {}}
    if not images:
        return []
    if len(images) == 1:
        return [{"id": "one_image", "level": "high", "columns": [],
                 "text": "There is one image. It can be described, not compared."}]
    named = [c for c in columns if tools._UNIT_NAME.search(c) and not TECHNICAL.search(c)]  # noqa: SLF001
    full = [c for c in named if columns[c].keys() >= images]
    alone = next((c for c in full if len(set(columns[c].values())) == 1
                  and not tools._TRAIT_NAME.search(c)), None)  # noqa: SLF001
    if alone and not any(len(set(columns[c].values())) > 1 for c in named):
        return [{"id": "one_patient", "level": "high", "columns": [alone],
                 "text": f"All {len(images)} images are from one {_plain(alone)}. They can be described, not compared."}]
    unit = next((c for c in full if len(set(columns[c].values())) > 1), None)
    who = columns[unit] if unit else {i: i for i in images}
    word = "patient" if unit is None or re.search("patient", unit, re.I) else _plain(unit)
    many = {"mouse": "mice"}.get(word, f"{word}s") if unit else "images"

    def groups_of(column, technical=False):
        """`{value: its patients}` where the column groups the samples, else None. One value a patient is a name or a
        measurement (a slide, an age), unless the column says it describes them: one patient a stage is a design."""
        held: dict = {}
        for image, value in columns[column].items():
            held.setdefault(value, set()).add(who[image])
        if not 1 < len(held) <= MOST_GROUPS:
            return None
        if len(held) < len(set(who.values())):
            return held
        return held if not technical and tools._TRAIT_NAME.search(column) else None  # noqa: SLF001

    technical = {c: g for c in columns if TECHNICAL.search(c) and (g := groups_of(c, True))}
    grouping = {c: g for c in columns if c != unit and c not in named and c not in technical
                and not TECHNICAL.search(c) and (g := groups_of(c))}
    out = []

    def add(id_, level, held, text):
        out.append({"id": id_, "level": level, "columns": list(held), "text": text})

    for t in technical:
        for g, patients in grouping.items():
            inside, around = _sits_in(columns[t], columns[g]), _sits_in(columns[g], columns[t])
            if inside and around:
                add("lined_up", "high", (g, t),
                    f"Each {_plain(g)} group is its own {_plain(t)}. A difference between the groups could be the "
                    f"{_plain(t)}, and nothing in this data can tell which.")
            elif inside:
                add("lined_up", "medium", (g, t),
                    f"No {_plain(t)} holds more than one {_plain(g)} group. Part of a difference between the groups could "
                    f"be the {_plain(t)}.")
            elif around:
                add("lined_up", "medium", (g, t),
                    f"Each {_plain(g)} group is in one {_plain(t)} only. A difference between two groups that do not share "
                    f"a {_plain(t)} could be the {_plain(t)}.")
    for g, patients in grouping.items():
        few = sorted(((len(p), v) for v, p in patients.items() if len(p) < MIN_PATIENTS))
        if few:
            said = ", ".join(f"{v} has {n}" for n, v in few[:3]) + (f", and {len(few) - 3} more" if len(few) > 3 else "")
            add("few_patients", "high" if len(patients) - len(few) < 2 else "medium", (g,),
                f"Too few {many} to compare {_plain(g)}: {said}. A group needs at least {MIN_PATIENTS}.")
    names = list(grouping)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if _sits_in(columns[a], columns[b]) and _sits_in(columns[b], columns[a]):
                add("same_split", "low", (a, b),
                    f"{_plain(a)} and {_plain(b)} split the samples the same way: a result about one is as much about the "
                    "other.")
    return sorted(out, key=lambda w: _LEVELS.index(w["level"]))[:MOST]


def could_be(document, column) -> str | None:
    """One sentence for a difference between the groups of `column` that may be their batches'; None where the two can
    be told apart."""
    from plexora.plugins.scimap.server import tools

    if not column:
        return None
    try:
        found = next((w for w in warnings(tools._sample_rows(document))  # noqa: SLF001
                      if w["id"] == "lined_up" and w["level"] == "high" and column in w["columns"]), None)
    except Exception:  # noqa: BLE001 -- the result stands without it
        return None
    if found is None:
        return None
    other = _plain(next(c for c in found["columns"] if c != column))
    return f"This could be the {other}: each {_plain(column)} group is its own {other}."


def of(notebook_id) -> list:
    from plexora.plugins.scimap.server import store, tools

    return warnings(tools._sample_rows(store.load(notebook_id)))  # noqa: SLF001
