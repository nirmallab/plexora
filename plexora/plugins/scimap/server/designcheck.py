"""What is wrong with the design of the samples, said before anyone compares them.

    warnings(rows, said)  `[{id, level, columns, text}]`, the worst first, from `{image: {column: value}}`
    of(notebook_id)       the same for a notebook, with what a person said of its design (`declared`)

What is looked for, in the sample details alone (no result is opened), is read off the values, whatever a column is
called:

    one_patient, one_image   nothing can be compared
    lined_up                 each group is its own batch, a column a person listed as one (high): a difference between
                             the groups cannot be told from one between batches. Or a column that sits inside the
                             groups (medium): finer than them, its values holding several images each, it is what the
                             images may share (a patient, a block, a slide)
    same_split               two columns that split the samples the same way. Nobody said which columns are batches
                             (medium): nothing can tell the two apart, and a result about one is held at "Weak". One
                             column under two spellings, or a pair a person's list of batches leaves out (low)
    few_patients             a group with fewer than three patients
    in_two_groups            a patient with images in more than one group (high): those images are not separate
                             samples, and the patient belongs to no one group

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
            # Empty, or a number that is not one ("nan", as a table writes it), is no value. The word "none" is one:
            # a group may be called that.
            if text and text.casefold() != "nan" and value == value:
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
                elif batches is None:
                    add("same_split", "medium", (a, b),
                        f"{_plain(a)} and {_plain(b)} split the samples the same way; nothing here can tell them apart. "
                        "Nobody has said whether either is a batch.")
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
        if _batch(g) or unit is None or len(set(who.values())) == len(who):
            continue
        several = sorted({p for p in set(who.values()) if sum(p in held for held in patients.values()) > 1})
        if several:
            n, of = len(several), len(set(who.values()))
            add("in_two_groups", "high", (g, unit),
                f"{n} of {of} {many} {'has' if n == 1 else 'have'} images in more than one {_plain(g)} group: "
                + ", ".join(several[:3]) + (f", and {n - 3} more" if n > 3 else "")
                + f". Images of one {word} are not separate samples.")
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


def crossing(rows, by) -> list:
    """`[(column, values, images, [value, ...])]`: the columns finer than the groups of `by` whose values hold several
    images, most of them inside one group and some (named) in more than one, the finest first. What the images may
    share where it does not sit cleanly inside the groups, whatever it is called. A column whose values are mostly in
    several groups is a grouping of its own (a site, a sex), and is not listed."""
    columns = _columns(rows)
    groups = columns.get(str(by or ""))
    if not groups:
        return []
    found = []
    for column, held in columns.items():
        values = len(set(held.values()))
        if column == by or not len(set(groups.values())) < values < len(held):
            continue
        spans: dict = {}
        for image in held.keys() & groups.keys():
            spans.setdefault(held[image], set()).add(groups[image])
        several = sorted(v for v, g in spans.items() if len(g) > 1)
        if several and 2 * len(several) < len(spans):
            found.append((column, values, len(held), several))
    return sorted(found, key=lambda f: -f[1])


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
        found = splits_as(warnings(tools._sample_rows(document), said), column)  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- the result stands without it
        return None
    if found is None:
        return None
    if found["id"] == "same_split":
        return found["text"]
    other = _plain(next(c for c in found["columns"] if c != column))
    return f"This could be the {other}: each {_plain(column)} group is its own {other}."


def splits_as(found, column) -> dict | None:
    """Of `warnings`, the one that says the groups of `column` are another column's too: a batch a person listed
    (`lined_up`, high) before a column nobody said anything of (`same_split`, medium)."""
    held = [w for w in found if column in w["columns"] and (w["id"], w["level"]) in (("lined_up", "high"),
                                                                                    ("same_split", "medium"))]
    return min(held, key=lambda w: w["id"] != "lined_up", default=None)


def of(notebook_id) -> list:
    from plexora.plugins.scimap.server import store, tools

    return warnings(tools._sample_rows(store.load(notebook_id)), declared(notebook_id))  # noqa: SLF001
