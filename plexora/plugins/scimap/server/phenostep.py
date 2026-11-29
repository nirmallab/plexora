"""Cell types from gates, with strict rules: the rule table as a SCIMAP Pro workflow (2026-11-29).

Each row of the table is a cell type: its name, the type it sits inside, and chip groups -- Has, Any of, Lacks,
May also have -- with an "only where measured" mark on any of their markers. A row with no markers is the
knowledge base's type of that name (a suggested row), weighed as SCIMAP Pro's automatic mode weighs it; a row
with markers is held strictly. The table goes to `sm.tl.autoPhenotype(workflow=...)` as its tree form, so every
reading and naming step is SCIMAP Pro's; Plexora only orchestrates (owner 2026-11-27).

A step saved before strict rules (no `engine`) keeps `sm.sc.phenotype` until the person reruns it with strict
rules (`engine: "strict"`).
"""

from __future__ import annotations

ROW_KEYS = ("pos", "any", "neg", "may", "ifm")
FEATURE = "strict_rules"


def strict(p) -> bool:
    """Whether this step runs the strict engine: new steps do, a step saved before them keeps sc.phenotype."""
    return (p or {}).get("engine") == "strict"


def _markers(values, panel) -> list:
    out = []
    for m in values or []:
        m = str(m)
        if m in panel and m not in out:
            out.append(m)
    return out


def clean_rows(rules, work) -> list:
    """`[{parent, name, pos, any, neg, may, ifm, kb}]`: named rows, markers on the panel, each parent above.
    A row with no marker is a knowledge-base row (`kb`)."""
    panel = set(work.get("markers") or [])
    out, names = [], set()
    for rule in rules or []:
        if not isinstance(rule, dict):
            continue
        name = str(rule.get("name") or "").strip()[:80]
        if not name:
            continue
        pos = _markers(rule.get("pos"), panel)
        groups = []
        for g in rule.get("any") or []:
            g = _markers(g if isinstance(g, list) else [g], panel)
            if g and g not in groups:
                groups.append(g)
        neg = [m for m in _markers(rule.get("neg"), panel) if m not in pos]
        may = [m for m in _markers(rule.get("may"), panel) if m not in pos and m not in neg]
        named = set(pos) | {m for g in groups for m in g} | set(neg)
        ifm = [m for m in _markers(rule.get("ifm"), panel) if m in named]
        parent = str(rule.get("parent") or "all").strip() or "all"
        if parent != "all" and parent not in names:
            raise ValueError(f"{name} sits inside {parent}, which is not defined above it.")
        names.add(name)
        out.append({"parent": parent, "name": name, "pos": pos, "any": groups, "neg": neg, "may": may,
                    "ifm": ifm, "kb": not (pos or groups or neg)})
    return out


def clean_states(states, work, names) -> list:
    """`[{name, pos, neg, on}]`: states with a marker; `on` the types they sit on (empty: any type)."""
    panel = set(work.get("markers") or [])
    out = []
    for s in states or []:
        if not isinstance(s, dict) or not str(s.get("name") or "").strip():
            continue
        pos, neg = _markers(s.get("pos"), panel), _markers(s.get("neg"), panel)
        if not (pos or neg):
            continue
        on = [str(t) for t in s.get("on") or [] if str(t) in names]
        out.append({"name": str(s["name"]).strip()[:80], "pos": pos, "neg": [m for m in neg if m not in pos],
                    "on": on})
    return out


def tree(rows, states=()) -> dict:
    """The rows as SCIMAP Pro's workflow tree (`sm.hl.markerGraph.toWorkflow(form="tree")`'s shape): nested
    types, each with its chip groups (`parts`) and the row it came from (`line`, 1-based)."""
    nodes, roots = {}, []
    for i, r in enumerate(rows):
        node = {"name": r["name"], "line": i + 1, "children": []}
        if not r.get("kb"):
            node["parts"] = {"has": r["pos"], "any_of": r["any"], "lacks": r["neg"], "may": r["may"],
                             "if_measured": r["ifm"]}
        nodes[r["name"]] = node
        (nodes[r["parent"]]["children"] if r["parent"] != "all" else roots).append(node)
    return {"types": roots,
            "states": [{"name": s["name"], "parts": {"has": s["pos"], "lacks": s["neg"]}, "on": s["on"] or None}
                       for s in states]}


def used(rows, states=()) -> list:
    """The markers the rows and states name (each needs a gate)."""
    out = set()
    for r in rows:
        out |= set(r["pos"]) | {m for g in r["any"] for m in g} | set(r["neg"]) | set(r["may"])
    for s in states:
        out |= set(s["pos"]) | set(s["neg"])
    return sorted(out)


def plan_kwargs(p, work, rows, states, label, image, layer) -> dict:
    """`tl.autoPhenotype`'s arguments for the table."""
    kwargs = {"workflow": tree(rows, states), "layer": layer, "label": label, "imageId": image,
              "mode": p.get("mode") or "conservative", "recompute": True}
    if p.get("tissue"):
        kwargs["tissue"] = str(p["tissue"])
    return kwargs


# -- helpers the table calls (each only SCIMAP Pro) ------------------------------------------------------------


def _sm():
    from plexora.plugins.scimap.server.adapter import scimappro

    return scimappro()


def suggest(work, *, tissue=None, rules=False) -> list:
    """Rows of the knowledge base's cell types for this panel (`sm.hl.markerGraph.workflow`): one row per type,
    no markers (the knowledge base's own), or with `rules` each written out as its own markers."""
    found = _sm().hl.markerGraph.workflow(list(work.get("markers") or []), tissue=tissue, modality="protein",
                                          form="tree", rules=rules, names="channel")
    return rows_from_tree(found)


def rows_from_tree(found) -> list:
    """Table rows from SCIMAP Pro's workflow tree: a node's chip groups (`parts`), or none for a bare name."""
    rows = []

    def walk(nodes, parent):
        for node in nodes or []:
            parts = node.get("parts") or {}
            rows.append({"parent": parent, "name": node["name"], "pos": list(parts.get("has") or []),
                         "any": [list(g) for g in parts.get("any_of") or []], "neg": list(parts.get("lacks") or []),
                         "may": list(parts.get("may") or []), "ifm": list(parts.get("if_measured") or [])})
            walk(node.get("children"), node["name"])

    walk(found.get("types"), "all")
    return rows


def states_from_tree(found) -> list:
    out = []
    for s in found.get("states") or []:
        parts = s.get("parts") or {}
        out.append({"name": s["name"], "pos": list(parts.get("has") or []), "neg": list(parts.get("lacks") or []),
                    "on": list(s.get("on") or [])})
    return out


def check(work, p) -> dict:
    """`sm.hl.markerGraph.checkWorkflow` on the table: `{ok, problems: [{row, severity, message}], mode,
    types: [{row, callable}]}`; `row` is the table's row (0-based), None for the table as a whole."""
    rows = clean_rows(p.get("rules"), work)
    states = clean_states(p.get("states"), work, {r["name"] for r in rows})
    if not rows:
        return {"ok": False, "problems": [], "mode": None, "types": []}
    out = _sm().hl.markerGraph.checkWorkflow(tree(rows, states), list(work.get("markers") or []),
                                             tissue=p.get("tissue") or None, modality="protein")
    index = {r["name"]: i for i, r in enumerate(rows)}
    byId = {t["id"]: t for t in out.get("types") or []}

    def row_of(problem):
        if problem.get("line"):
            return problem["line"] - 1
        t = byId.get(problem.get("type"))
        return index.get(t["name"]) if t else None

    return {"ok": bool(out.get("ok")), "mode": out.get("mode"),
            "problems": [{"row": row_of(x), "severity": x["severity"], "message": x["message"]}
                         for x in out.get("problems") or []],
            "types": [{"row": (t.get("line") or 0) - 1, "callable": bool(t.get("callable"))}
                      for t in out.get("types") or [] if t.get("line")]}


def text(work, p) -> str:
    """The table as the workflow text SCIMAP Pro runs (`toWorkflow(fromWorkflow(...), form="text")`)."""
    rows = clean_rows(p.get("rules"), work)
    states = clean_states(p.get("states"), work, {r["name"] for r in rows})
    sm = _sm()
    document = sm.hl.markerGraph.fromWorkflow(tree(rows, states), list(work.get("markers") or []),
                                              tissue=p.get("tissue") or None, modality="protein")
    return sm.hl.markerGraph.toWorkflow(document, form="text", names="channel")


def read(work, source) -> dict:
    """Rows and states from a workflow's text, an `sc.phenotype` table (CSV text) or a saved name."""
    import io

    import pandas as pd

    sm = _sm()
    value = source
    if isinstance(source, str) and "\n" in source and source.split("\n", 1)[0].count(",") >= 2:
        value = pd.read_csv(io.StringIO(source))           # an sc.phenotype table
    document = sm.hl.markerGraph.fromWorkflow(value, list(work.get("markers") or []), modality="protein")
    found = sm.hl.markerGraph.toWorkflow(document, form="tree", names="channel")
    return {"rules": rows_from_tree(found), "states": states_from_tree(found)}


def library() -> list:
    return [{"name": x["name"], "types": x["types"]} for x in _sm().hl.markerGraph.workflows()]


def save(work, p, name, overwrite=False) -> str:
    rows = clean_rows(p.get("rules"), work)
    states = clean_states(p.get("states"), work, {r["name"] for r in rows})
    if not rows:
        raise ValueError("Add at least one cell type before saving.")
    return _sm().hl.markerGraph.saveWorkflow(tree(rows, states), name, overwrite=overwrite)


def load(work, name) -> dict:
    return read(work, _sm().hl.markerGraph.loadWorkflow(name))


def requirements(record) -> list:
    """The run's "not met" counts, largest first (`record["requirements"]["not_met"]`), for the result."""
    req = (record or {}).get("requirements") or {}
    return list(req.get("not_met") or [])[:12]
