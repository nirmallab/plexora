"""The marker graph as a profile reads it: its contexts found in a sentence, its markers found in a panel.

Every function takes the graph (`biocognia_markers.load()`) or None. Without
the package there is no graph: no context is found, no marker is known, and
nothing is guessed in its place.
"""

from __future__ import annotations

import re
import weakref

from ._say import american

TISSUE = ("tissue", "anatomical_site")
#: Words for a whole class of diseases. In a question they say what is asked ("does fibrosis differ"), not what the
#: tissue has, so only a sample column says one.
GENERAL = ("neoplasm", "infectious disease", "genetic disorder", "injury", "fibrosis", "infertility")
#: Phrases that hold a tissue's name and mean something else.
_ASIDE = re.compile(r"\bblood[\s-]+(?:vessels?|supply|flow)\b|\btertiary\s+lymphoid\s+\w+"
                    r"|\blymphoid\s+(?:aggregate|follicle|structure|cluster|cell)s?\b", re.I)
_LOOKUPS: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def load():
    """The marker graph, with what the person added to it; None when the package is not installed."""
    try:
        import biocognia_markers
    except ImportError:
        return None
    return biocognia_markers.load()


def _key(text) -> str:
    # One spelling for "tumour" and "tumor", "oesophagus" and "esophagus", on both sides of the match.
    words = re.findall(r"\w+", str(text).casefold())
    return " ".join(words).replace("tumour", "tumor").replace("ae", "e").replace("oe", "e")


def _acronym(name) -> bool:
    return re.fullmatch(r"\w+", str(name)) is not None and sum(c.isupper() for c in str(name)) >= 2


def _lookup(graph) -> dict:
    """`{name's key: (context, the acronym as written or None)}`; a context's own name wins over a synonym."""
    held = _LOOKUPS.get(graph)
    if held is None:
        held = {}
        for context, item in graph.contexts.items():
            for name in item.get("synonyms") or ():
                held.setdefault(_key(name), (context, str(name) if _acronym(name) else None))
        held.update({_key(context): (context, None) for context in graph.contexts})
        _LOOKUPS[graph] = held
    return held


def context_of(graph, name) -> str | None:
    """The context `name` names, whole and in any case or spelling."""
    if graph is None or not name:
        return None
    return (_lookup(graph).get(_key(name)) or (None,))[0]


def contexts_in(graph, text, *, acronyms: bool = True, general: bool = True) -> list:
    """`[(context, the words that say it)]`: the contexts `text` names, the longest name first and each word read once.

    A name is a run of whole words, a plural allowed; an acronym counts only as it is written ("as stated" is not
    AS, angiosarcoma). Text that does not state what the tissue is (an objective, a column named for something else)
    is read without `general`: the words for a whole class of diseases, and acronyms of two letters (ES cells, UM). A
    value that may be a code is read without any of the `acronyms`."""
    if graph is None or not text:
        return []
    lookup = _lookup(graph)
    words = re.findall(r"\w+", _ASIDE.sub(" . ", str(text)))
    hits = []
    longest = max((key.count(" ") + 1 for key in lookup), default=0)
    for start in range(len(words)):
        for end in range(start + 1, min(len(words), start + longest) + 1):
            said = " ".join(words[start:end])
            found = lookup.get(_key(said)) or (lookup.get(_key(said[:-1])) if said.endswith("s") else None)
            if found is None:
                continue
            context, acronym = found
            if acronym is not None and (not acronyms or said != acronym or not general and len(said) < 3):
                continue
            if not general and context in GENERAL:
                continue
            hits.append((start, end, context, said))
    out, used = [], set()
    for start, end, context, said in sorted(hits, key=lambda h: (h[0] - h[1], h[0])):
        if used.intersection(range(start, end)):
            continue
        used.update(range(start, end))
        if context not in [c for c, _ in out]:
            out.append((context, said))
    return _narrowest(graph, out)


def _narrowest(graph, found) -> list:
    """Without a context that another one found is a kind of: melanoma, not also neoplasm."""
    wider = {w for context, _ in found for w in graph.context_chain(context)[1:]}
    return [(context, said) for context, said in found if context not in wider]


def is_tissue(graph, context) -> bool:
    return (graph.contexts.get(context) or {}).get("kind") in TISSUE


def shown(context) -> str:
    """A context's name as a person reads it here."""
    return american(context)


def read_panel(graph, names, *, genes: bool = False) -> dict:
    """`{ids: {name: marker id}, missing, unclear, technical}`: what the graph makes of each name.

    `genes`: the names are gene symbols, matched as symbols. Most genes mark no cell type, so one the graph lacks is
    not listed as missing."""
    names = [str(n) for n in names or ()]
    out: dict = {"ids": {}, "missing": [], "unclear": [], "technical": []}
    if graph is None or not names:
        return out
    if genes:
        symbols: dict = {}
        for ident, item in graph.markers.items():
            for gene in item.get("gene") or ():
                symbols.setdefault(str(gene).upper(), ident)
        out["ids"] = {n: symbols[n.upper()] for n in names if n.upper() in symbols}
        return out
    from biocognia_markers import resolve

    for name in names:
        found = resolve.identify(graph, name)
        if found["status"] == "resolved":
            out["ids"][name] = found["id"]
        else:
            out[{"technical": "technical", "ambiguous": "unclear"}.get(found["status"], "missing")].append(name)
    return out


def measured(graph, names) -> set:
    """Every marker id a panel measures, a gene behind several markers counted for each of them."""
    if graph is None:
        return set()
    symbols = {str(n).upper() for n in names or ()}
    return set(read_panel(graph, names)["ids"].values()) | {
        ident for ident, item in graph.markers.items() if symbols & {str(g).upper() for g in item.get("gene") or ()}}
