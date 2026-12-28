"""What a marker panel can name, before anything is run: BioCognia's marker graph, asked about the cell types a
question is about.

The graph is SCIMAP Pro's (`sm.hl.markerGraph`); nothing about a marker or a cell type is written here. For each
cell type: the panel's markers it is known by, the other cells that carry them, and the markers that would settle
it. For the panel: the rules that keep the asked types apart (a protein panel is named by gating), and whether it is
large enough for clusters to be a second look.
"""

from __future__ import annotations

import re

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


def _speaks_of(node, name) -> bool:
    """Whether a marker's own description names this cell type (Ly6G: "in mouse tissue it marks neutrophils")."""
    text = " ".join(str(node.get(k) or "") for k in ("lineage_text", "expression", "note"))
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
    out, kin = [], []
    for asked in cell_types:
        found = _named(asked, defined) or {}
        own = [i for i in found.get("own") or () if i in channel]
        by_word = [] if own else [n["id"] for n in nodes.values() if n.get("id") in channel
                                  and _speaks_of(n, found.get("name") or asked)]
        known_by = own or by_word
        others = list(dict.fromkeys(names.get(a.get("family"), str(a.get("family")).replace("_", " "))
                                    for i in known_by for a in (found.get("alternatives") or {}).get(i, ())))
        sure = found.get("status") not in ("unresolvable", None) and bool(own)
        above = [i for i in found.get("path") or () if i != found.get("id")]
        row = {"asked": asked, "known_by": [channel[i] for i in known_by], "also_on": others[:MOST],
               "would_help": [] if sure else [said.get(i, i) for i in found.get("missing") or ()][:MOST],
               "sure": sure}
        if by_word:
            row["note"] = _sentence(nodes[channel[by_word[0]]], found.get("name") or asked)
        if not known_by:
            row["note"] = "No marker of this panel names it."
        out.append({k: v for k, v in row.items() if v not in ([], "", None)})
        kin.append({"id": found.get("id"), "above": above,
                    # The markers of what it is a kind of (a CD8 T cell is a T cell: CD3), nearest last.
                    "with": [channel[i] for t in above for i in (by_id.get(t) or {}).get("own") or ()
                             if i in channel and t != "immune"]})
    few = len(markers) <= FEW
    return {"panel": f"{len(markers)} markers: {', '.join(markers[:40])}" + (", ..." if len(markers) > 40 else ""),
            "cell_types": out, "rules": rules(out, kin), "name_by": "gating",
            "why": (f"{len(markers)} markers are too few for clusters to be cell types. " if few else "")
            + "Gate the markers, then name the cells by rule.",
            **({} if few else {"second_look": "Clusters can help on this panel: for populations no rule names, and "
                                              "where a gate looks wrong. Run `cluster` after the cells are named."})}


def _sentence(node, name) -> str:
    """The sentence of a marker's description that speaks of the cell type."""
    said = [s.strip() for k in ("note", "lineage_text", "expression") for s in re.split(r"(?<=[.;])\s+", str(node.get(k) or ""))]
    return next((s for s in said if _speaks_of({"note": s}, name)), "")


def _canonical(row) -> str:
    node = row.get("node") or {}
    return str(node.get("canonical") or row.get("name") or node.get("id"))


def rules(rows, kin) -> list:
    """Rules that keep the asked types apart: a cell positive for the markers of two of them is given to neither.
    A type that is a kind of another one asked for sits inside it (`parent`)."""
    named = [(r, k) for r, k in zip(rows, kin) if r.get("known_by")]
    out = []
    for r, k in named:
        inside = [(r2, k2) for r2, k2 in named if k2["id"] and k2["id"] in k["above"]]
        parent = max(inside, key=lambda x: k["above"].index(x[1]["id"]))[0]["asked"] if inside else None
        has = ([] if parent else k["with"][-1:]) + r["known_by"][:1]
        others = [r2["known_by"][0] for r2, k2 in named
                  if r2 is not r and k2["id"] not in k["above"] and k["id"] not in k2["above"]
                  and not (parent and k2["id"] and not set(k2["above"]) & {i["id"] for _r, i in inside})]
        lacks = [m for m in dict.fromkeys(others) if m not in has]
        out.append({"name": r["asked"], "rule": ", ".join([f"{m}+" for m in dict.fromkeys(has)] + [f"{m}-" for m in lacks]),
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
                       "name, use that column as it is: do not gate or name the cells again unless the person asks."}
    return _fresh(document, work, cell_types)


def _fresh(document, work, cell_types) -> dict:
    from plexora.plugins.scimap.server import phenostep, tools

    if tools._rna(work):  # noqa: SLF001
        return {"panel": f"{len(work.get('markers') or [])} genes", "name_by": "clustering",
                "why": "This is transcript counts, not a stained panel: cluster the cells and name the clusters."}
    named = next((c for c in reversed(document["cells"]) if c.get("tool") == "celltypes"), None)
    species = phenostep.species_of((named or {}).get("params") or {})
    return check(work.get("markers") or [], cell_types, species=species)
