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

import re

ROW_KEYS = ("pos", "any", "neg", "may", "ifm")
FEATURE = "strict_rules"


def strict(p) -> bool:
    """Whether this step runs the strict engine: new steps do, a step saved before them keeps sc.phenotype."""
    return (p or {}).get("engine") == "strict"


def auto(p) -> bool:
    """The Cell Type Builder's Automatic route: SCIMAP Pro's automatic mode as it is, with no workflow."""
    return (p or {}).get("route") == "auto"


# A rule as the Cell Type Builder writes it (`(CD68+ or CD163+), CD3e-; CD45±`, `CD45-?`): pieces between commas,
# semicolons, brackets, "or" and "and", each a marker and its sign. SCIMAP Pro parses and checks the rule; this
# only lists the panel's markers it names, for the gates a run needs.
_PIECES = re.compile(r"[,;()]|\s+(?:or|and)\s+", re.IGNORECASE)
_SIGNS = ("+/-", "\u00b1", "+", "-", "\u2212")


def rule_markers(rule, panel) -> list:
    """The panel's markers a rule names, each with its sign: `[(marker, sign)]` in the order written."""
    out = []
    for piece in _PIECES.split(str(rule or "")):
        token = piece.strip().rstrip("?").strip()
        sign = next((x for x in _SIGNS if token.endswith(x)), "")
        name = token[: len(token) - len(sign)].strip().strip('"').strip()
        if name in panel and (name, sign) not in out:
            out.append((name, sign))
    return out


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
        # The builder writes a rule as text, which may hold what chip groups cannot (alternatives); it goes to
        # SCIMAP Pro as written.
        written = str(rule.get("rule") or "").strip()[:600]
        row = {"parent": parent, "name": name, "pos": pos, "any": groups, "neg": neg, "may": may,
               "ifm": ifm, "kb": not (pos or groups or neg or written)}
        if written:
            row["rule"] = written
        out.append(row)
    return out


def clean_states(states, work, names) -> list:
    """`[{name, pos, neg, on}]`: states with a marker; `on` the types they sit on (empty: any type)."""
    panel = set(work.get("markers") or [])
    out = []
    for s in states or []:
        if not isinstance(s, dict) or not str(s.get("name") or "").strip():
            continue
        written = str(s.get("rule") or "").strip()[:600]
        named = rule_markers(written, panel) if written else []
        pos = _markers(s.get("pos"), panel) or [m for m, sign in named if sign == "+"]
        neg = _markers(s.get("neg"), panel) or [m for m, sign in named if sign in ("-", "\u2212")]
        if not (pos or neg):
            continue
        on = [str(t) for t in s.get("on") or [] if str(t) in names]
        state = {"name": str(s["name"]).strip()[:80], "pos": pos, "neg": [m for m in neg if m not in pos], "on": on}
        if written:
            state["rule"] = written
        out.append(state)
    return out


def tree(rows, states=(), kb=True) -> dict:
    """The rows as SCIMAP Pro's workflow tree (`sm.hl.markerGraph.toWorkflow(form="tree")`'s shape): nested
    types, each with its chip groups (`parts`) and the row it came from (`line`, 1-based). `kb=False` borrows
    nothing from the knowledge base (`@knowledge base none`): every type needs its own rule."""
    nodes, roots = {}, []
    for i, r in enumerate(rows):
        node = {"name": r["name"], "line": i + 1, "children": []}
        if r.get("rule"):
            node["rule"] = r["rule"]
        elif not r.get("kb"):
            node["parts"] = {"has": r["pos"], "any_of": r["any"], "lacks": r["neg"], "may": r["may"],
                             "if_measured": r["ifm"]}
        nodes[r["name"]] = node
        (nodes[r["parent"]]["children"] if r["parent"] != "all" else roots).append(node)
    return {"types": roots,
            "states": [{"name": s["name"], "on": s["on"] or None,
                        **({"rule": s["rule"]} if s.get("rule") else {"parts": {"has": s["pos"], "lacks": s["neg"]}})}
                       for s in states],
            **({} if kb else {"header": {"knowledge_base": "none"}})}


#: The names tl.autoPhenotype gives a cell it cannot call, one two types claim, and the suffix of a likely call.
LABELS = {"unknown": "Unknown", "conflict": "Conflict", "likely": " (likely)"}


def context_of(p):
    """The one context SCIMAP Pro reads: the disease when one is set, else the tissue."""
    return p.get("disease") or p.get("tissue") or None


def used(rows, states=(), panel=()) -> list:
    """The markers the rows and states name (each needs a gate); a written rule's markers on the `panel`."""
    out = set()
    panel = set(panel or ())
    for r in rows:
        out |= set(r["pos"]) | {m for g in r["any"] for m in g} | set(r["neg"]) | set(r["may"])
        out |= {m for m, _ in rule_markers(r.get("rule"), panel)}
    for s in states:
        out |= set(s["pos"]) | set(s["neg"])
        out |= {m for m, _ in rule_markers(s.get("rule"), panel)}
    return sorted(out)


def matched(p, work) -> dict:
    """The person's marker matches (`{channel: marker}`, the Cell Type Builder's Match markers) as
    `tl.autoPhenotype(markers=)`: `{channel: {"target": marker}}`; a channel set aside is left out."""
    panel = set(work.get("markers") or [])
    return {str(ch): {"target": str(v)} for ch, v in ((p or {}).get("matches") or {}).items()
            if str(ch) in panel and v not in (None, "", "not", "not_a_marker")}


def plan_kwargs(p, work, rows, states, label, image, layer) -> dict:
    """`tl.autoPhenotype`'s arguments: the table as a workflow, or none on the Automatic route (SCIMAP Pro's
    automatic mode as it is); the context (the disease when set, else the tissue); the person's matches."""
    kwargs = {"layer": layer, "label": label, "imageId": image, "mode": p.get("mode") or "conservative",
              "recompute": True}
    if not auto(p):
        kwargs["workflow"] = tree(rows, states, kb=p.get("kb") is not False)
    context = context_of(p)
    if context:
        kwargs["tissue"] = str(context)
    for key, default in LABELS.items():
        if isinstance(p.get(key), str) and p[key] != default and (p[key].strip() or key == "likely"):
            kwargs[key] = p[key]
    given = matched(p, work)
    if given:
        kwargs["markers"] = given
    if p.get("kb_states") is False:
        kwargs["states"] = False
    if p.get("uncertainty"):
        kwargs["uncertainty"] = True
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


_MATCHED_BY = {"id": "exact", "alias": "alias", "normalised": "spelling", "gene": "gene name"}


def _match_row(r) -> dict:
    """One `sm.ai.matchMarkers` row in the builder's shape: `{ch, st, to, by}` matched, `{ch, st, opts:
    [[name, score]]}` to check, `{ch, st, why}` not a marker or unmatched."""
    row = {"ch": r["channel"], "st": r["state"]}
    if r["state"] == "matched":
        row.update(to=r.get("canonical"), by=_MATCHED_BY.get(r.get("matched_by"), r.get("matched_by") or ""))
    elif r["state"] == "check":
        row["opts"] = [[o["canonical"], o.get("score")] for o in r.get("options") or []]
        if not row["opts"]:
            row.update(st="unmatched", why=r.get("reason") or "not in the marker graph")
    else:
        why = (r.get("reason") or "").removesuffix(" by its name")
        row["why"] = why[2:] if why.startswith("a ") else why
    return row


def builder_data(work, *, tissue=None, disease=None, matches=None) -> dict:
    """What the Cell Type Builder reads for one step, all from SCIMAP Pro.

    - `match`: `sm.ai.matchMarkers` on the panel, one row per channel;
    - `text`: the knowledge base's cell types for this panel and context as workflow text, every type written
      as its own rule (`hl.markerGraph.workflow(form="text", rules=True)`, channel names), with the person's
      matches applied (`markers=`): the builder's starting tree and its reference for what a bare name means;
    - `unresolvable`: `{type name: why}` for the types the panel cannot call;
    - `unused`: `{channel: why}` for the channels no type or state reads.

    `matches` is the person's `{channel: marker name}`; "not" or "" sets a channel aside. One context goes to
    SCIMAP Pro: the disease when one is set, else the tissue."""
    sm = _sm()
    channels = list(work.get("markers") or [])
    context = disease or tissue or None
    rows = [_match_row(r) for r in (sm.ai.matchMarkers(channels).get("rows") or [])]
    if matches is None:
        # Before the person has chosen: SCIMAP Pro's closest marker for each channel to check, so the tree
        # holds the types those would give (the builder hides them until the match is confirmed).
        matches = {r["ch"]: r["opts"][0][0] for r in rows if r["st"] == "check" and r.get("opts")}
    given = {str(ch): ("not_a_marker" if v in (None, "", "not") else str(v)) for ch, v in matches.items()
             if str(ch) in channels}
    cover = sm.ai.markerCoverage(channels, tissue=context, modality="protein", matches=given or None)
    text = sm.hl.markerGraph.workflow(channels, tissue=context, modality="protein", form="text", rules=True,
                                      names="channel", markers=cover.get("markers_given") or None)
    unresolvable = {u["name"]: (u.get("why") or {}).get("text") or "" for u in
                    ((cover.get("types") or {}).get("unresolvable") or []) if u.get("name")}
    unused = {x["channel"]: "; ".join(x.get("gaps") or []) or "no cell type reads it"
              for x in ((cover.get("markers") or {}).get("insufficient") or [])}
    # Each marker the panel's channels name, with its class (lineage, state, ...): the builder offers state
    # markers when a state is written and lineage markers for a type.
    classes = _marker_classes()
    named = {r.get("to") for r in rows} | {o[0] for r in rows for o in r.get("opts") or []} | set(given.values())
    kb_markers = [[name, [], classes[name]] for name in sorted(x for x in named if x in classes)]
    return {"match": rows, "text": text, "unresolvable": unresolvable, "unused": unused, "kbMarkers": kb_markers}


def _marker_classes() -> dict:
    """`{marker name: class}` for every marker in SCIMAP Pro's marker graph (`hl.markerGraph.draw` nodes)."""
    nodes = _sm().hl.markerGraph.draw(plot=False)["nodes"]
    found = nodes[nodes["kind"] == "marker"]
    return {str(n): (c if isinstance(c, str) else "") for n, c in zip(found["name"], found["class"])}


def rows_from_tree(found) -> list:
    """Table rows from SCIMAP Pro's workflow tree: a node's chip groups (`parts`), or none for a bare name."""
    rows = []

    def walk(nodes, parent):
        for node in nodes or []:
            parts = node.get("parts") or {}
            row = {"parent": parent, "name": node["name"], "pos": list(parts.get("has") or []),
                   "any": [list(g) for g in parts.get("any_of") or []], "neg": list(parts.get("lacks") or []),
                   "may": list(parts.get("may") or []), "ifm": list(parts.get("if_measured") or [])}
            if node.get("rule"):
                row["rule"] = node["rule"]              # as written: alternatives have no chip groups
            rows.append(row)
            walk(node.get("children"), node["name"])

    walk(found.get("types"), "all")
    return rows


def states_from_tree(found) -> list:
    out = []
    for s in found.get("states") or []:
        parts = s.get("parts") or {}
        state = {"name": s["name"], "pos": list(parts.get("has") or []), "neg": list(parts.get("lacks") or []),
                 "on": list(s.get("on") or [])}
        if s.get("rule"):
            state["rule"] = s["rule"]
        out.append(state)
    return out


def check(work, p) -> dict:
    """`sm.hl.markerGraph.checkWorkflow` on the table: `{ok, problems: [{row, severity, message}], mode,
    types: [{row, callable}]}`; `row` is the table's row (0-based), None for the table as a whole."""
    rows = clean_rows(p.get("rules"), work)
    states = clean_states(p.get("states"), work, {r["name"] for r in rows})
    if not rows:
        return {"ok": False, "problems": [], "mode": None, "types": []}
    out = _sm().hl.markerGraph.checkWorkflow(tree(rows, states, kb=p.get("kb") is not False),
                                             list(work.get("markers") or []), tissue=context_of(p), modality="protein")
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
    document = sm.hl.markerGraph.fromWorkflow(tree(rows, states, kb=p.get("kb") is not False),
                                              list(work.get("markers") or []), tissue=context_of(p), modality="protein")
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


def markers(query, limit=12) -> list:
    """Knowledge-base markers close to what a person types, best first (`sm.ai.matchMarkers` on the text): the
    builder's marker search. `[[name, other name it matched by or ""]]`."""
    query = str(query or "").strip()[:60]
    if not query:
        return []
    bare = _bare(query)
    # Every marker whose name holds the text, names that start with it first ("CD2": CD2, CD20, CD21, ...);
    # then SCIMAP Pro's own match for what a name does not hold (another name, a spelling: panCK).
    names = sorted((n for n in _marker_classes() if bare in _bare(n)),
                   key=lambda n: (not _bare(n).startswith(bare), len(n), n.lower()))
    row = (_sm().ai.matchMarkers([query], limit=limit).get("rows") or [{}])[0]
    found = [[n, ""] for n in names]
    if row.get("state") == "matched" and row.get("canonical"):
        hit = row["canonical"]
        found = [[hit, "" if _bare(hit) == bare or bare in _bare(hit) else query]] + found
    found += [[o["canonical"], ""] for o in row.get("options") or [] if o.get("canonical")]
    seen, out = set(), []
    for name, by in found:
        if name not in seen:
            seen.add(name)
            out.append([name, by])
    return out[:limit]


def _bare(text) -> str:
    """A marker name as the search compares it: lower case, no spaces, dashes, dots, brackets."""
    return re.sub(r"[\s\-_.()]", "", str(text).lower())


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
