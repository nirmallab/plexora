"""Marker names across the tables of one notebook, before they are joined.

The join keeps the markers every table has, by name (working.prepare,
`join="inner"`). Three kinds of difference stand between tables that hold the
same markers, and each is treated as what it is:

* Written differently -- "CD3" / "cd3", "Ki-67" / "Ki67", "CD8a " with a space.
  The same characters once case, spaces and punctuation are set aside, and no
  table holds both. Matched without asking (one name, the one most tables
  use), shown on the Preprocess step, and kept apart if the person says so.
* The same marker under another name -- "PTPRC" / "CD45", "aSMA" / "SMA",
  "CD68_mean" / "CD68". The marker graph (or a measurement word added to the
  name) says they could be one marker; whether they ARE is the scientist's
  call, so they are suggested and never applied unasked.
* In some tables only -- left out of the join, and listed with the tables
  that have them.

The person's own renames (Preprocess's Rename markers, and an accepted
suggestion) are applied first, to whichever table holds the name.
"""

from __future__ import annotations

import functools
import re

#: Words a quantification tool adds to a marker's name for the statistic it
#: measured ("CD68_mean", "CD3 Cell Intensity"). Taken off to suggest a match,
#: never to match by themselves.
_MEASURE_WORDS = ("cellintensity", "nucleusintensity", "cytoplasmintensity", "membraneintensity",
                  "intensity", "mean", "median", "average", "avg", "integrated", "total")


@functools.lru_cache(maxsize=1 << 16)
def trivial_key(name) -> str:
    """A name with case, spaces and punctuation set aside: "Ki-67 " -> "ki67"."""
    return "".join(ch for ch in str(name).casefold() if ch.isalnum())


def _measure_key(name) -> str:
    key = trivial_key(name)
    for word in _MEASURE_WORDS:
        if key.endswith(word) and len(key) > len(word):
            return key[: -len(word)]
        if key.startswith(word) and len(key) > len(word):
            return key[len(word):]
    return key


@functools.lru_cache(maxsize=1)
def _graph():
    try:
        from biocognia_markers import load

        return load()
    except Exception:  # noqa: BLE001 -- no graph: no alias suggestions, everything else stands
        return None


def _graph_ids(names) -> dict:
    """{name: marker id} for the names the marker graph resolves to exactly one marker."""
    graph = _graph()
    if graph is None or not names:
        return {}
    try:
        from biocognia_markers import resolve

        found = resolve.resolve(graph, list(names))
    except Exception:  # noqa: BLE001
        return {}
    return {e["channel"]: e["id"] for e in found.get("resolved") or () if e.get("id")}


def _apply(names, rename) -> list:
    return [str(rename.get(n, n)) for n in names]


def plan(tables: dict, rename=None, keep_apart=(), strip=None, suggest=True) -> dict:
    """What the join of `tables` (`{project: [marker names as read]}`, in the
    notebook's order) will hold.

    Returns `{renames, matched, common, left_out, only_in, suggest}`:
    `renames` is `{project: {name in the table: name joined}}` (the person's
    renames and the automatic matches together); `matched` lists the automatic
    matches (`{to, names}`); `common` the markers every table will have, in the
    first table's order; `left_out` the rest; `only_in` `{name: [projects]}`
    for each name left out; `suggest` the possible matches only the scientist
    can confirm (`{to, names, why, tables}`).
    """
    rename = {str(k): str(v) for k, v in (rename or {}).items() if str(v or "").strip()}
    keep = {str(n) for n in (keep_apart or ())}
    projects = list(tables)
    # The person's renames first (keyed by a table's own name, or that name with `strip` removed).
    own, trimmed = {}, []
    for project in projects:
        names = [str(n) for n in tables[project] or ()]
        mapping = {}
        for name in names:
            seen = name.replace(strip, "") if strip else name
            new = rename.get(name) or rename.get(seen)
            if not new and name != name.strip() and name.strip():
                # Spaces around a name are never part of it: "CD8a " is CD8a.
                new = name.strip()
                trimmed.append(name)
            if new and new != name:
                mapping[name] = new
        own[project] = mapping
    joined = {p: _apply([str(n) for n in tables[p] or ()], own[p]) for p in projects}

    # Written differently: one name per spelling group, if no table holds two of its spellings.
    renames = {p: dict(own[p]) for p in projects}
    matched = []
    if len(projects) > 1:
        groups = {}
        for p in projects:
            for name in joined[p]:
                groups.setdefault(trivial_key(name), {}).setdefault(name, []).append(p)
        for spellings in groups.values():
            if len(spellings) < 2 or keep & set(spellings):
                continue
            holders = [p for ps in spellings.values() for p in ps]
            if len(holders) != len(set(holders)):
                continue  # a table holds two of them: they are two columns, never one
            order = {name: min(projects.index(p) for p in ps) for name, ps in spellings.items()}
            to = max(spellings, key=lambda n: (len(spellings[n]), -order[n]))
            for name, ps in spellings.items():
                if name == to:
                    continue
                for p in ps:
                    source = next((k for k, v in renames[p].items() if v == name), name)
                    renames[p][source] = to
            matched.append({"to": to, "names": sorted((n for n in spellings if n != to), key=str.casefold)})
        joined = {p: _apply([str(n) for n in tables[p] or ()], renames[p]) for p in projects}

    sets = [set(joined[p]) for p in projects]
    common_set = set.intersection(*sets) if sets else set()
    first = joined[projects[0]] if projects else []
    common = [m for m in dict.fromkeys(first) if m in common_set]
    every = list(dict.fromkeys(m for p in projects for m in joined[p]))
    left_out = sorted((m for m in every if m not in common_set), key=lambda v: (v.casefold(), v))
    only_in = {m: [p for p in projects if m in joined[p]] for m in left_out}
    for name in dict.fromkeys(trimmed):
        matched.append({"to": name.strip(), "names": [name]})
    out = {"renames": {p: r for p, r in renames.items() if r}, "matched": matched, "common": common,
           "left_out": left_out, "only_in": only_in, "suggest": []}
    if suggest and len(projects) > 1 and left_out:
        out["suggest"] = _suggestions(left_out, only_in, common, len(projects), keep)
    return out


def _suggestions(left_out, only_in, common, n_tables, keep) -> list:
    """Names left out that could be one marker: the same marker in the graph,
    or the same name once a measurement word is taken off. Only names held by
    different tables, and only where together they reach more tables than any
    one of them does."""
    ids = _graph_ids(left_out)
    keys = {name: _measure_key(name) for name in left_out}
    sharing = {}
    for name, key in keys.items():
        sharing[key] = sharing.get(key, 0) + 1
    by = {}
    for name in left_out:
        if name in keep:
            continue
        if ids.get(name):
            by.setdefault(("graph", ids[name]), []).append(name)
        key = keys[name]
        if key and key != trivial_key(name) or sharing[key] > 1:
            by.setdefault(("measure", key), []).append(name)
    out, used = [], set()
    for (kind, _key), names in by.items():
        names = [n for n in dict.fromkeys(names) if n not in used]
        if len(names) < 2:
            continue
        holders = [p for n in names for p in only_in[n]]
        if len(holders) != len(set(holders)):
            continue
        reach = len(set(holders))
        if reach <= max(len(only_in[n]) for n in names):
            continue
        # The name most tables use; a plain name before one with a measurement word.
        to = max(names, key=lambda n: (len(only_in[n]), _measure_key(n) == trivial_key(n), -names.index(n)))
        why = ("the marker graph reads them as one marker" if kind == "graph"
               else "the same name with a measurement word added")
        out.append({"to": to, "names": [n for n in names if n != to], "why": why,
                    "tables": {n: only_in[n] for n in names},
                    "complete": reach == n_tables})
        used.update(names)
    return out
