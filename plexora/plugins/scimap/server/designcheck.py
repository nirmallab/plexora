"""What is wrong with the design of the samples, said before anyone compares them.

    warnings(rows, said)  `[{id, level, columns, text}]`, the worst first, from `{image: {column: value}}`
    of(notebook_id)       the same for a notebook, with what a person said of its design (`declared`)

What is looked for, in the sample details alone (no result is opened), is read off the values, whatever a column is
called:

    one_patient, one_image   nothing can be compared
    lined_up                 two columns that split the samples the same way (high): a difference between the groups of
                             one cannot be told from one between the groups of the other. Or one that sits inside the
                             other (medium): a column finer than the groups, whose values hold several images each, is
                             what the images may share (a patient, a block, a slide)
    few_patients             a group with fewer than three patients
    same_split               two columns that are one under two spellings, or a pair a person's list of batches leaves out

Which column is the patient and which are batches is what a person said (`declared`: the study's profile). A column's
name is only the default for counting patients where nobody said; it never decides what lines up.

`level` is `high` (a group comparison means nothing), `medium` (it is weakened) or `low` (worth knowing, not worth
saying on the page).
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


def _same_words(a, b) -> bool:
    """Whether two columns that split the samples the same way also hold the same values, spelled another way."""
    def plain(value):
        return "".join(ch for ch in str(value).casefold() if ch.isalnum())

    return all(plain(a[image]) == plain(b[image]) for image in a.keys() & b.keys())


def warnings(rows, said=None) -> list:
    """`said`: what a person said of the design, `{unit: column, batches: [column, ...]}`, each only where they did."""
    from plexora.plugins.scimap.server import tools

    columns = _columns(rows)
    images = {str(i) for i in rows or {}}
    if not images:
        return []
    if len(images) == 1:
        return [{"id": "one_image", "level": "high", "columns": [],
                 "text": "There is one image. It can be described, not compared."}]
    said = said or {}
    batches = None if said.get("batches") is None else {str(c) for c in said["batches"]}
    told = str(said["unit"]) if said.get("unit") and str(said["unit"]) in columns else None
    # The patient: the column a person named, else (a default, for counting only) one named like a patient.
    named = [told] if told else [c for c in columns if tools._UNIT_NAME.search(c) and not TECHNICAL.search(c)]  # noqa: SLF001
    full = [c for c in named if columns[c].keys() >= images]
    alone = next((c for c in full if len(set(columns[c].values())) == 1
                  and (c == told or not tools._TRAIT_NAME.search(c))), None)  # noqa: SLF001
    if alone and not any(len(set(columns[c].values())) > 1 for c in named):
        return [{"id": "one_patient", "level": "high", "columns": [alone],
                 "text": f"All {len(images)} images are from one {_plain(alone)}. They can be described, not compared."}]
    unit = next((c for c in full if len(set(columns[c].values())) > 1), None)
    who = columns[unit] if unit else {i: i for i in images}
    word = "patient" if unit is None or re.search("patient", unit, re.I) else _plain(unit)
    many = {"mouse": "mice"}.get(word, f"{word}s") if unit else "images"

    def groups_of(column):
        """`{value: its patients}` where the column groups the samples, else None. One value a patient is a name or a
        measurement (a slide, an age), unless the column says it describes them: one patient a stage is a design."""
        held: dict = {}
        for image, value in columns[column].items():
            held.setdefault(value, set()).add(who[image])
        if not 1 < len(held) <= MOST_GROUPS:
            return None
        if len(held) < len(set(who.values())):
            return held
        return held if tools._TRAIT_NAME.search(column) and not _batch(column) else None  # noqa: SLF001

    def _batch(column) -> bool:
        """Whether nobody would compare by it: a batch a person listed, else (a default) one named like one."""
        return column in batches if batches is not None else bool(TECHNICAL.search(column))

    grouping = {c: g for c in columns if c != unit and c not in named and (g := groups_of(c))}
    # What a grouping is held against: every column that is not the patient under another name (one value a patient).
    others = [c for c in columns if c != unit and c not in named and len(set(columns[c].values())) > 1
              and not (_sits_in(columns[c], who) and _sits_in(who, columns[c]))]
    out, paired, twins = [], set(), set()

    def add(id_, level, held, text):
        out.append({"id": id_, "level": level, "columns": list(held), "text": text})

    for g in grouping:
        for o in others:
            if o == g or frozenset((g, o)) in paired:
                continue
            inside, around = _sits_in(columns[o], columns[g]), _sits_in(columns[g], columns[o])
            if inside and around:
                paired.add(frozenset((g, o)))
                twins.add(o)
                a, b = (o, g) if batches and g in batches and o not in batches else (g, o)
                if _same_words(columns[a], columns[b]) or (batches is not None and not {a, b} & batches):
                    add("same_split", "low", (a, b),
                        f"{_plain(a)} and {_plain(b)} split the samples the same way: a result about one is as much "
                        "about the other.")
                else:
                    add("lined_up", "high", (a, b),
                        f"Each {_plain(a)} group is its own {_plain(b)}. A difference between the {_plain(a)} groups "
                        f"cannot be told from one between the {_plain(b)} groups, and nothing in this data can tell "
                        "which.")
            elif inside and g not in twins and len(set(columns[o].values())) < len(columns[o]):
                # Finer than the groups, some value holding several images: what the images of a group may share.
                add("lined_up", "medium", (g, o),
                    f"No {_plain(o)} holds more than one {_plain(g)} group: {len(columns[o])} images share "
                    f"{len(set(columns[o].values()))} values of {_plain(o)}. Images that share one may not be "
                    f"independent, and part of a difference between the groups could be the {_plain(o)}.")
    for g, patients in grouping.items():
        if _batch(g):
            continue
        few = sorted(((len(p), v) for v, p in patients.items() if len(p) < MIN_PATIENTS))
        if few:
            told_ = ", ".join(f"{v} has {n}" for n, v in few[:3]) + (f", and {len(few) - 3} more" if len(few) > 3 else "")
            add("few_patients", "high" if len(patients) - len(few) < 2 else "medium", (g,),
                f"Too few {many} to compare {_plain(g)}: {told_}. A group needs at least {MIN_PATIENTS}.")
    return sorted(out, key=lambda w: _LEVELS.index(w["level"]))[:MOST]


def nested(rows, by, said=None) -> list:
    """`[(column, values, images)]`: the columns finer than the groups of `by` whose values never span two groups and
    hold several images each, the finest first. Each is something the images of a group may share, whatever it is
    called; the one a person named as the patient comes first."""
    columns = _columns(rows)
    groups = columns.get(str(by or ""))
    if not groups:
        return []
    found = []
    for column, held in columns.items():
        values = len(set(held.values()))
        if column == by or not len(set(groups.values())) < values < len(held) or not _sits_in(held, groups):
            continue
        found.append((column, values, len(held)))
    first = str((said or {}).get("unit") or "")
    return sorted(found, key=lambda f: (f[0] != first, -f[1]))


def declared(notebook_id) -> dict:
    """What a person said of the design, in the study's profile: `{unit, batches}`, each only where they said it."""
    try:
        from plexora.intelligence.profile import store as profiles
        from plexora.plugins.scimap.server import profile

        held = profile._store(notebook_id)  # noqa: SLF001
        if held is None:
            return {}
        told = ((profiles._layer(profiles.node(held), "said").get("design") or {}).get("value") or {})  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- the design is read without what was said of it
        return {}
    return {k: told[k] for k in ("unit", "batches") if told.get(k) is not None}


def could_be(document, column) -> str | None:
    """One sentence for a difference between the groups of `column` that may be another column's; None where the two
    can be told apart."""
    from plexora.plugins.scimap.server import tools

    if not column:
        return None
    try:
        said = declared((document or {}).get("id")) if (document or {}).get("id") else {}
        found = next((w for w in warnings(tools._sample_rows(document), said)  # noqa: SLF001
                      if w["id"] == "lined_up" and w["level"] == "high" and column in w["columns"]), None)
    except Exception:  # noqa: BLE001 -- the result stands without it
        return None
    if found is None:
        return None
    other = _plain(next(c for c in found["columns"] if c != column))
    return f"This could be the {other}: each {_plain(column)} group is its own {other}."


def of(notebook_id) -> list:
    from plexora.plugins.scimap.server import store, tools

    return warnings(tools._sample_rows(store.load(notebook_id)), declared(notebook_id))  # noqa: SLF001
