"""What a marker panel can name, before anything is run: BioCognia's marker graph, asked about the cell types a
question is about.

The graph is SCIMAP Pro's (`sm.hl.markerGraph`); nothing about a marker or a cell type is written here. For each
cell type: the panel's markers it is known by, the other cells that carry them, and the markers that would settle
it. For the panel: the rules that keep the asked types apart (a protein panel is named by gating), and whether it is
large enough for clusters to be a second look.
"""

from __future__ import annotations

import functools
import re

from plexora.plugins.scimap.server import naming

#: How many of the missing markers, and of a marker's other carriers, are named.
MOST = 6
#: A panel this small cannot separate cell types by clustering at all.
FEW = 10


def _fold(text) -> str:
    """A cell type's name as it is compared: letters and digits, one spelling of the plural."""
    words = re.findall(r"[a-z0-9]+", str(text or "").lower())
    return "".join(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words)


def _named(asked, types):
    """The graph's cell type called `asked`, or None."""
    want = _fold(asked)
    short = want[:-4] if want.endswith("cell") else want
    for same in (lambda t: {_fold(t.get("id")), _fold(t.get("name"))},
                 lambda t: {_fold(re.sub(r"\(.*?\)", "", str(t.get("name")))), _fold(t.get("name")).removesuffix("cell")}):
        for t in types:
            if {want, short} & same(t):
                return t
    return None


def _read(asked, types) -> tuple:
    """`(the graph's cell type `asked` is, what its name says)` for a name the graph does not write that way: "CTL",
    "malignant cells", "exhausted T cells". The type itself, else the nearest it is a kind of that the graph has; for a
    tumor, the lineage tumors come from that this panel can name."""
    # "beta cells" is the one type with those words in its name, before the ontology is asked: there are other beta cells.
    said = naming.cell_type(asked)
    words = set(naming.key(asked).split())
    longer = {t["id"]: len(set(naming.key(t.get("name")).split()) - words) for t in types
              if words and words < set(naming.key(t.get("name")).split())}
    held = [t for t in types if longer.get(t["id"]) == min(longer.values(), default=0) and longer.get(t["id"])]
    if len(held) == 1 and not said.get("how", "").startswith("name"):
        return held[0], {}
    found = [t for ref, name in said.get("kinds") or () for t in types
             if (ref and t.get("cl_id") == ref) or _fold(t.get("name")) == _fold(name)]
    if said.get("tumor"):
        found = [t for t in found if t.get("own")] or found
    return (found[0] if found else None), said


#: What turns a description around ("not immune cells", "never epithelial"), to the end of its sentence; and what is
#: said of a marker too weak to name a cell by.
_NOT = re.compile(r"\b(?:not|never|no|without|except|unlike|excludes?|absent|negative|lost by|lost in|rather than)\b[^.;]*", re.I)
_DIM = re.compile(r"\b(?:dim|dimmer|weak|weakly|faint|low)\b", re.I)


def _said_of(text) -> str:
    """The parts of a marker's description that say which cells carry it."""
    return " ".join(part for part in re.split(r"(?<=[.;])\s+", _NOT.sub(" ", str(text or ""))) if not _DIM.search(part))


def _speaks_of(node, name) -> bool:
    """Whether a marker's own description names this cell type (Ly6G: "in mouse tissue it marks neutrophils"). "Never
    tumor cells" does not."""
    text = " ".join(_said_of(node.get(k)) for k in ("lineage_text", "expression", "note"))
    words = [w[:-1] if w.endswith("s") else w for w in re.findall(r"[a-z0-9]+", str(name).lower()) if w not in ("cell", "cells")]
    return bool(words) and all(re.search(rf"\b{re.escape(w)}s?\b", text.lower()) for w in words)


def check(markers, cell_types, *, species=None) -> dict:
    """`{panel, cell_types: [{asked, known_by, also_on, would_help, sure}], rules, name_by, why}` for channel names
    `markers` and the types as a person said them."""
    from plexora.plugins.scimap.server.adapter import scimappro

    graph = scimappro().hl.markerGraph
    markers = [str(m) for m in markers]
    nodes = {m: (row.get("node") or {}) for m, row in zip(markers, graph.lookup(markers)["markers"]) if row.get("found")}
    channel = {node["id"]: m for m, node in reversed(list(nodes.items())) if node.get("id")}
    defined = graph.definitions(markers, **({"species": species} if species else {}))["types"]
    names = {t["id"]: t["name"] for t in defined}
    lacking = sorted({i for t in defined for i in t.get("missing") or ()})
    said = {i: _canonical(row) for i, row in zip(lacking, graph.lookup(lacking)["markers"])} if lacking else {}
    by_id = {t["id"]: t for t in defined}
    # Nothing named: every type this panel has a marker of its own for. "Immune" holds the others and names none.
    cell_types = list(cell_types or [t["name"] for t in defined if t["id"] != "immune" and t.get("status") not in ("unresolvable", None)
                                     and any(i in channel for i in t.get("own") or ())][:20])
    out, kin = [], []
    for asked in cell_types:
        found, read = _named(asked, defined), {}
        meant = found
        if found is None:
            found, read = _read(asked, defined)
            meant = found
            if found and not read.get("tumor") and read.get("kinds") and read["kinds"][0][0] != found.get("cl_id"):
                meant = None    # only what it is a kind of is known: a lymphocyte, an immune cell
            # What the graph has no markers for on this panel is named by what it is a kind of (an M2 macrophage).
            while found and not any(i in channel for i in found.get("own") or ()) and by_id.get(found.get("parent")):
                found = by_id[found["parent"]]
        found = found or {}
        own = [i for i in found.get("own") or () if i in channel]
        broader = bool(found) and found is not meant
        sure = found.get("status") not in ("unresolvable", None) and bool(own) and not broader
        kinds = [] if own and not broader else [
            _with_markers(t, channel) for t in defined
            if found and found["id"] in (t.get("path") or ()) and t is not found and any(i in channel for i in t.get("own") or ())]
        by_word = [] if own else [n["id"] for n in nodes.values() if n.get("id") in channel
                                  and _speaks_of(n, found.get("name") or asked)] if _is_type(asked, found) and not kinds else []
        known_by = own or by_word
        others = list(dict.fromkeys(names.get(a.get("family"), str(a.get("family")).replace("_", " "))
                                    for i in known_by for a in (found.get("alternatives") or {}).get(i, ())))
        above = [i for i in found.get("path") or () if i != found.get("id")]
        row = {"asked": asked, "known_by": [channel[i] for i in known_by], "also_on": others[:MOST],
               "kinds_here": kinds[:MOST], "would_help": [] if sure else [said.get(i, i) for i in (meant or {}).get("missing") or ()][:MOST],
               "sure": sure}
        if read or (found and _fold(found["name"]) != _fold(asked)):
            row["read_as"] = found.get("name")
        state = [m for m, n in nodes.items() if m not in row["known_by"] and any(_speaks_of(n, w) for w in _states(read, asked))]
        if state:
            row["state_shown_by"] = state[:MOST]
        if by_word:
            row["note"] = _sentence(nodes[channel[by_word[0]]], found.get("name") or asked)
        if broader and known_by:
            row["note"] = (f"These name {found['name']}, which is broader: they do not tell {asked} from its other kinds."
                           + (" Name it from the kinds above that belong to it." if kinds else ""))
        elif kinds:
            row["note"] = "No marker of its own here: name it from the kinds above."
        if read.get("tumor") and known_by:
            row["note"] = TUMOR
        if not known_by and not kinds:
            row["note"] = "No marker of this panel names it." if _is_type(asked, found) else NO_TYPE
        out.append({k: v for k, v in row.items() if v not in ([], "", None)})
        kin.append({"id": found.get("id"), "above": above, "broader": broader, "own": bool(own),
                    # The markers of what it is a kind of (a CD8 T cell is a T cell: CD3), nearest last.
                    "with": [channel[i] for t in above for i in (by_id.get(t) or {}).get("own") or ()
                             if i in channel and t != "immune"]})
    few = len(markers) <= FEW
    nameable = [] if all(r["sure"] for r in out) else [
        _with_markers(t, channel) for t in defined
        if t.get("status") not in ("unresolvable", None) and any(i in channel for i in t.get("own") or ())]
    return {"panel": f"{len(markers)} markers: {', '.join(markers[:40])}" + (", ..." if len(markers) > 40 else ""),
            "cell_types": out, **({"this_panel_names": nameable} if nameable else {}), "rules": rules(out, kin),
            "name_by": "gating",
            "why": (f"{len(markers)} markers are too few for clusters to be cell types. " if few else "")
            + "Gate the markers, then name the cells by rule. " + PLAIN,
            **({} if few else {"second_look": "Clusters can help on this panel: for populations no rule names, and "
                                              "where a gate looks wrong. Run `cluster` after the cells are named."})}


#: Said with the rules, where a "-" for every other type is the usual habit.
PLAIN = ("A rule says what a type has. A cell that fits two types is settled by SCIMAP Pro; each \"-\" more leaves such "
         "cells with no name, so write one only where the biology needs it.")
#: A tumor cell is named by the lineage it comes from.
TUMOR = ("Named by the lineage tumors come from here: normal cells of it carry the same markers. Where the sample holds both, "
         "where they lie and how they look tells them apart.")
NO_TYPE = ("Not a cell type known by this name. A structure is found from its cells: name those, then outline or find where "
           "they gather. Else ask by the cell's usual name.")


def _with_markers(t, channel) -> str:
    return f"{t['name']} ({', '.join(channel[i] for i in t['own'] if i in channel)})"


def _is_type(asked, found) -> bool:
    return bool(found) or bool(naming.cell_type(asked)) or bool(re.search(r"\bcells?\b", str(asked), re.I))


def _states(read, asked) -> list:
    """The words of `asked` that say what the cells are doing, not what they are (exhausted, proliferating, M2)."""
    kept = [str(s) for s in (read or {}).get("states") or ()]
    # A cell that proliferates is written "cycling" as often.
    kept += ["cycling"] if any(k.lower().startswith(("prolif", "divid")) for k in kept) else []
    return kept + ([m.group(0)] if (m := re.search(r"\bM[12]\b", str(asked))) else [])


def _sentence(node, name) -> str:
    """The sentence of a marker's description that speaks of the cell type."""
    said = [s.strip() for k in ("note", "lineage_text", "expression") for s in re.split(r"(?<=[.;])\s+", str(node.get(k) or ""))]
    return next((s for s in said if _speaks_of({"note": s}, name)), "").rstrip(";")


def _canonical(row) -> str:
    node = row.get("node") or {}
    return str(node.get("canonical") or row.get("name") or node.get("id"))


def rules(rows, kin) -> list:
    """Rules by what each asked type carries: any of its own markers, with its lineage's. A type that is a kind of
    another one asked for sits inside it (`parent`). What a type lacks is written only where another asked type carries
    the same marker: SCIMAP Pro settles a cell that fits two (spill, strength, neighbors), and a "-" for every other type
    left 47% of cells with no name on 12 images where these rules leave 17% (2026-12-30)."""
    named = [(r, k) for r, k in zip(rows, kin) if r.get("known_by") and not k.get("broader")]

    def carries(r, k):
        return r["known_by"] if k.get("own") else r["known_by"][:1]

    out = []
    for r, k in named:
        inside = [(r2, k2) for r2, k2 in named if k2["id"] and k2["id"] in k["above"]]
        parent = max(inside, key=lambda x: k["above"].index(x[1]["id"]))[0]["asked"] if inside else None
        own = carries(r, k)
        has = [m for m in ([] if parent else k["with"][-1:]) if m not in own]
        shared = [(r2, k2) for r2, k2 in named if r2 is not r and k2["id"] not in k["above"] and k["id"] not in k2["above"]
                  and set(carries(r2, k2)) & set(own)]
        lacks = [m for r2, k2 in shared for m in [*k2["with"][-1:], *carries(r2, k2)] if m not in own and m not in has]
        said = [f"{m}+" for m in has] + [f"({' or '.join(f'{m}+' for m in own)})" if len(own) > 1 else f"{own[0]}+"]
        out.append({"name": r["asked"], "rule": ", ".join(said + [f"{m}-" for m in dict.fromkeys(lacks)]),
                    **({"parent": parent} if parent else {})})
    return out


def of_notebook(notebook_id, cell_types) -> dict:
    from plexora.plugins.scimap.server import agentsteps, notebooks, store

    document = store.load(notebook_id)
    work = notebooks.work_of(document)
    there = agentsteps.labelled(notebook_id)
    if there:
        return {**_fresh(document, work, cell_types), "cell_types_there": {c: v[:agentsteps.TYPES_NAMED] for c, v in there.items()},
                "use": "The cells are named already. When the type asked about is among them, under this or another "
                       "name, use that column as it is: do not gate or name the cells again unless the person asks. A finer one "
                       "(a CD8 T cell where they say T cell) is named with the rules here."}
    return _fresh(document, work, cell_types)


@functools.lru_cache(maxsize=32)
def _nameable(markers, species) -> tuple:
    """`((name, its markers here, what it is a kind of), ...)`: every type a panel can name, and how the names a person
    gives are read against them (`_id_of`)."""
    return tuple((r["asked"], tuple(r.get("known_by") or ()), rule.get("parent")) for r, rule in (
        (r, next((x for x in made["rules"] if x["name"] == r["asked"]), {})) for made in [check(markers, None, species=species)]
        for r in made["cell_types"]) if r.get("sure"))


@functools.lru_cache(maxsize=256)
def _same_type(markers, species, said) -> str:
    """The panel's own name of a cell type as this data calls it: "Tumor" is epithelial here, "T cells" a T cell."""
    row = check(markers, [said], species=species)["cell_types"][0]
    return row.get("read_as") or row["asked"]


def finer(document, work, held, gated) -> list:
    """The types the gates could name that no column of cell types has: with "T cell" there, a CD8 T cell and a Treg.
    A question about one of them is not answered by the coarser type."""
    from plexora.plugins.scimap.server import phenostep, tools

    types = [v for k, values in held.items() if not k.startswith("quality") for v in values]
    if tools._rna(work) or not types or not gated:  # noqa: SLF001
        return []
    named = next((c for c in reversed(document["cells"]) if c.get("tool") == "celltypes"), None)
    panel, species = tuple(work.get("markers") or ()), phenostep.species_of((named or {}).get("params") or {})
    ready = {m.split(" (in ")[0] for m in gated}
    there = {_fold(_same_type(panel, species, v)) for v in types[:40] if not _UNNAMED.search(v)} | {_fold(v) for v in types}
    return [name for name, markers, _parent in _nameable(panel, species) if _fold(name) not in there and set(markers) <= ready]


#: Labels that name no type: what was left without one, and clusters by number.
_UNNAMED = re.compile(r"^(unknown|unassigned|other|none|nan|all|\W*|.*\d+)$", re.I)


def _fresh(document, work, cell_types) -> dict:
    from plexora.plugins.scimap.server import phenostep, tools

    if tools._rna(work):  # noqa: SLF001
        return {"panel": f"{len(work.get('markers') or [])} genes", "name_by": "clustering",
                "why": "This is transcript counts, not a stained panel: cluster the cells and name the clusters."}
    named = next((c for c in reversed(document["cells"]) if c.get("tool") == "celltypes"), None)
    species = phenostep.species_of((named or {}).get("params") or {})
    return check(work.get("markers") or [], cell_types, species=species)
