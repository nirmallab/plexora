"""Knowing what is not known: where the profile runs past what the marker graph and the panel can say.

Each gap is `{kind, what, then, about}`: what is not known in a sentence, the names it is about, and what to do next:

    lookup   search a paper or a protein database
    task     ask the person: only they can know
    say      say it is not known here; nothing run on this data would tell

A gap is no finding and moves no status.
"""

from __future__ import annotations

import re

from ..record import mapping
from . import _graph
from ._say import american

#: States an objective may ask about beside the ones the record already reads in a name (`mapping.states`).
STATES = ("activated", "senescent", "apoptotic")
MOST_NAMED = 8


def _values(profile, name) -> list:
    value = ((profile or {}).get(name) or {}).get("value")
    return [] if not value else [value] if isinstance(value, str) else [str(v) for v in value]


def _list(names) -> str:
    more = f" and {len(names) - MOST_NAMED} more" if len(names) > MOST_NAMED else ""
    return ", ".join(names[:MOST_NAMED]) + more


def gaps(profile, markers=None, objective: str = "") -> list:
    """What is not known about this study, the most useful to settle first. `markers`: the marker graph."""
    graph = markers if markers is not None else _graph.load()
    if graph is None:
        return [{"kind": "graph", "what": "The marker graph is not installed, so nothing here was checked against it.",
                 "then": "say", "about": []}]
    out = _context(profile, graph)
    panel = ((profile or {}).get("panel") or {}).get("value") or {}
    unclear, missing = list(panel.get("unclear") or ()), list(panel.get("missing") or ())
    if unclear:
        out.append({"kind": "marker", "what": f"{_list(unclear)}: the name fits more than one marker. "
                                              "Which antibody was used?", "then": "task", "about": unclear})
    if missing:
        out.append({"kind": "marker", "what": f"The marker graph does not know {_list(missing)}. What it marks, and "
                                              "where else it is found, is not known here.",
                    "then": "lookup", "about": missing})
    return out + _states(profile, graph, panel, objective)


def _context(profile, graph) -> list:
    tissue, disease = _values(profile, "tissue"), _values(profile, "disease")
    # A person who said "no disease" answered; a field nobody could read did not.
    told = {name for name in ("tissue", "disease") if ((profile or {}).get(name) or {}).get("from") == "person"}
    if not tissue and not disease and not told:
        return [{"kind": "tissue", "what": "Nothing says which tissue or disease this is, so marker exceptions and "
                                           "expected cell types cannot be told. Which is it?",
                 "then": "task", "about": []}]
    unknown = [name for name in [*tissue, *disease] if _graph.context_of(graph, name) is None]
    if not unknown:
        return []
    return [{"kind": "tissue", "what": f"The marker graph has nothing on {_list(unknown)}. Exceptions seen only there "
                                       "are not known here.", "then": "say", "about": unknown}]


def _vocabulary() -> dict:
    """`{state: [the stems of each of its spellings]}`, read once: the seed is loaded anew on every call."""
    try:
        spelled = {state: [state] for state in mapping.states()}
        for state, others in mapping.stateAliases().items():
            spelled.setdefault(state, [state]).extend(others)
    except Exception:  # noqa: BLE001 -- the seed is SCIMAP Pro's; without it, the ones named here
        spelled = {}
    for state in STATES:
        spelled.setdefault(state, [state])
    return {state: [[w[:max(4, len(w) - 3)] for w in _words(text)] for text in texts]
            for state, texts in spelled.items()}


def _words(text) -> list:
    return re.findall(r"[a-z0-9]+", str(text or "").casefold())


def _says(text, stems) -> bool:
    """Whether `text` says a state in one of its spellings, matched as `mapping.stateOf` does: by how its words start."""
    said = _words(text)
    return any(spelling and all(any(w.startswith(stem) for w in said) for stem in spelling) for spelling in stems)


def _states(profile, graph, panel, objective) -> list:
    vocabulary = _vocabulary() if objective else {}
    asked = [state for state, stems in vocabulary.items() if _says(objective, stems)]
    if not asked:
        return []
    measured = _graph.measured(graph, panel.get("covered"))
    here = {c for name in ("tissue", "disease") for value in _values(profile, name)
            for c in graph.context_chain(_graph.context_of(graph, value) or "")}
    out = []
    for state in asked:
        known = [item for item in graph.states.values() if (item.get("require") or item.get("any_of"))
                 and any(_says(name, vocabulary[state]) for name in [item["name"], *(item.get("aliases") or ())])
                 and (not item.get("contexts") or here & {_graph.context_of(graph, c) for c in item["contexts"]})]
        if not known:
            out.append({"kind": "state", "what": f"The objective says \"{state}\", and the marker graph has no marker "
                                                 "for it.", "then": "lookup", "about": [state]})
        elif not any(_reads(item, measured) for item in known):
            nearest = min(known, key=lambda item: (len(item.get("contexts") or ()) > 0, len(item.get("require") or ())
                                                   + len(item.get("any_of") or ()), item["name"]))
            out.append({"kind": "state", "what": f"The objective says \"{state}\", and this panel cannot read it. The "
                                                 f"marker graph reads it from {_needs(graph, nearest)}.", "then": "say", "about": [state]})
    return out


def _reads(item, measured) -> bool:
    return all(m in measured for m in item.get("require") or ()) and \
        all(any(m in measured for m in group) for group in item.get("any_of") or ())


def _needs(graph, item) -> str:
    name = lambda m: american((graph.markers.get(m) or {}).get("canonical") or m)  # noqa: E731
    return " and ".join([*[name(m) for m in item.get("require") or ()],
                         *[("one of " if len(g) > 1 else "") + ", ".join(name(m) for m in g[:5])
                           for g in item.get("any_of") or ()]])


__all__ = ["gaps"]
