"""How to read this: reading help for each view, and one interpretation line per step (proposal C7).

The words live in `guides/reading/<family>.yaml`, one file per view family
(`views.FAMILY`), seeded from the biologist review's drafts. Each view has a
question, patterns ("you see" -> "may mean" / "or"), what it cannot
conclude, common mistakes and what to look at next. What a plot shows is
labelled Observed; a reading of it is labelled Hypothesis. The page shows it
in the plot sidebar, beside the plot and never over it (PR-7,
BEGINNER-R4-13).

`line()` is the one interpretation line on a step's result: the family's
`line`, filled with the result's own count of groups where it names one. It
is always a hypothesis. Words such as `{feature}` are the lexicon's, filled
for the data's mode.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

READING_DIR = Path(__file__).resolve().parent.parent / "guides" / "reading"

#: Which fields describe the plot and which read it.
OBSERVED = ("question", "see", "cannot_conclude", "mistakes", "next")
HYPOTHESIS = ("may_mean", "or")


@lru_cache(maxsize=None)
def load(family) -> dict:
    """The family's reading file, or {} when there is none."""
    if not family or "/" in str(family) or "\\" in str(family):
        return {}
    path = READING_DIR / f"{family}.yaml"
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text()) or {}
    return data if isinstance(data, dict) else {}


def families() -> list[str]:
    return sorted(p.stem for p in READING_DIR.glob("*.yaml")) if READING_DIR.is_dir() else []


def family_of(tool_id) -> str | None:
    from plexora.plugins.scimap.server import views

    return views.FAMILY.get(tool_id)


#: Units an entry may hold its own words for (`px:`): what it says on pixel coordinates replaces the
#: same fields (BIOLOGIST-R5-03: no µm sentence on px data).
UNITS = ("px", "µm")


def tool_entry(family, tool_id) -> dict:
    """A tool's own words within its family (`tools.<tool>`: its `line`, and `patterns` put first on the views
    named in `first_on`), or {} (WP36: Cell types from gates reads the groups views with its own line)."""
    found = (load(family).get("tools") or {}).get(tool_id) if tool_id else None
    return found if isinstance(found, dict) else {}


def for_view(family, view_id, mode=None, unit=None, tool=None) -> dict | None:
    """One view's reading help with the words filled for `mode`, or None. On
    data whose coordinates are in `unit` ("px" or "µm"), the entry's own
    words for that unit replace the general ones. `tool`'s own patterns go
    first on the views it names."""
    from plexora.plugins.scimap.server import lexicon

    entry = (load(family).get("views") or {}).get(view_id)
    if not isinstance(entry, dict):
        return None
    own = entry.get(unit) if unit in UNITS else None
    entry = {k: v for k, v in entry.items() if k not in UNITS}
    if isinstance(own, dict):
        entry.update(own)
    extra = tool_entry(family, tool)
    if view_id in (extra.get("first_on") or ()) and extra.get("patterns"):
        entry["patterns"] = [*extra["patterns"], *(entry.get("patterns") or [])]
    return lexicon.fill_all(entry, mode)


def decorate(catalogue, tool_id, mode=None, unit=None):
    """`catalogue` (views.catalogue) with each view's `how_to_read` and the
    catalogue's `family`. A new dict: the cached body is never changed."""
    if not isinstance(catalogue, dict):
        return catalogue
    family = family_of(tool_id)
    views = []
    for view in catalogue.get("views") or []:
        found = for_view(family, view.get("id"), mode, unit, tool=tool_id)
        views.append({**view, "how_to_read": found} if found else dict(view))
    return {**catalogue, "views": views, "family": family}


def line(tool_id, body, mode=None) -> dict | None:
    """The step's one interpretation line, `{kind: "hypothesis", text}`, or
    None. A line that names the number of groups needs the result's groups."""
    from plexora.plugins.scimap.server import lexicon

    family = family_of(tool_id)
    template = tool_entry(family, tool_id).get("line") or load(family).get("line")
    if not isinstance(template, str) or not template.strip():
        return None
    if "{n}" in template:
        groups = [g for g in (body or {}).get("groups") or [] if isinstance(g, dict)]
        if len(groups) < 2:
            return None
        template = template.replace("{n}", str(len(groups)))
    return {"kind": "hypothesis", "text": lexicon.fill(template, mode)}


def look_next(tool_id, mode=None) -> str | None:
    """The step's next experiment (BIOLOGIST-12), the family's `look_next`,
    filled for `mode`: what the guided analysis's last card lists under
    Look next. None when the family has none."""
    from plexora.plugins.scimap.server import lexicon

    text = load(family_of(tool_id)).get("look_next")
    if not isinstance(text, str) or not text.strip():
        return None
    return lexicon.fill(" ".join(text.split()), mode)


def check(family=None) -> list[str]:
    """Problems in the reading files: an unknown view, a missing question, an
    empty pattern, a view of the catalogue without help. [] when sound."""
    from plexora.plugins.scimap.server import views

    problems = []
    for fam in [family] if family else families():
        data = load(fam)
        offered = {v.id for v in views.CATALOGUE.get(fam, ())}
        if data.get("family") != fam:
            problems.append(f"{fam}: family is {data.get('family')!r}")
        if not isinstance(data.get("line"), str) or not data["line"].startswith("Could mean"):
            problems.append(f"{fam}: no 'Could mean' line")
        if not isinstance(data.get("look_next"), str) or not data["look_next"].strip():
            problems.append(f"{fam}: no look_next")
        for view_id, entry in (data.get("views") or {}).items():
            if view_id not in offered:
                problems.append(f"{fam}/{view_id}: not a view of this family")
            if not (entry or {}).get("question"):
                problems.append(f"{fam}/{view_id}: no question")
            for i, p in enumerate((entry or {}).get("patterns") or []):
                if not (p.get("see") and p.get("may_mean")):
                    problems.append(f"{fam}/{view_id}: pattern {i} lacks see or may_mean")
        for view_id in offered - set(data.get("views") or {}):
            problems.append(f"{fam}/{view_id}: no reading help")
        for tool_id, extra in (data.get("tools") or {}).items():
            if extra.get("line") and not str(extra["line"]).startswith("Could mean"):
                problems.append(f"{fam}/{tool_id}: its line is not a 'Could mean' line")
            for view_id in extra.get("first_on") or ():
                if view_id not in offered:
                    problems.append(f"{fam}/{tool_id}: {view_id} is not a view of this family")
            for i, p in enumerate(extra.get("patterns") or []):
                if not (p.get("see") and p.get("may_mean")):
                    problems.append(f"{fam}/{tool_id}: pattern {i} lacks see or may_mean")
    return problems


__all__ = ["HYPOTHESIS", "OBSERVED", "READING_DIR", "check", "decorate", "families", "for_view", "line", "load",
           "look_next", "tool_entry"]
