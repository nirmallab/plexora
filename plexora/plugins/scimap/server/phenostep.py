"""Cell types from gates, with strict rules: the rule table as a SCIMAP Pro workflow (2026-11-29).

Each row of the table is a cell type: its name, the type it sits inside, and chip groups -- Has, Any of, Lacks,
May also have -- with an "only where measured" mark on any of their markers. A row with no markers is the
knowledge base's type of that name (a suggested row), weighed as SCIMAP Pro's automatic mode weighs it; a row
with markers is held strictly. The table goes to SCIMAP Pro's marker-graph engine (`sm.sc.phenotype(workflow=...)`;
`sm.tl.autoPhenotype` before SCIMAP Pro 0.1.38) as its tree form, so every reading and naming step is SCIMAP
Pro's; Plexora only orchestrates (owner 2026-11-27).

A step saved before strict rules (no `engine`) keeps the classic gating engine (`sm.sc.phenotype(method="classic")`;
plain `sm.sc.phenotype` before 0.1.38) until the person reruns it with strict rules (`engine: "strict"`).
"""

from __future__ import annotations

import html
import re

ROW_KEYS = ("pos", "any", "neg", "may", "ifm")
FEATURE = "strict_rules"


def strict(p) -> bool:
    """Whether this step runs the strict engine: new steps do, a step saved before them keeps the classic one."""
    return (p or {}).get("engine") == "strict"


def is_graph(effective) -> bool:
    """Whether a run, by its effective call (saved or new), ran SCIMAP Pro's marker-graph engine: `tl.autoPhenotype`
    before SCIMAP Pro 0.1.38, `sc.phenotype` without `method="classic"` since. A run saved on the classic engine
    (`sc.phenotype(phenotype=...)` before 0.1.38) did not."""
    effective = effective or {}
    key = effective.get("key")
    if key == "tl.autoPhenotype":
        return True
    kwargs = effective.get("kwargs") or {}
    return key == "sc.phenotype" and kwargs.get("method", "graph") != "classic" and "phenotype" not in kwargs


def auto(p) -> bool:
    """The Cell Type Builder's Automatic route: SCIMAP Pro's automatic mode as it is, with no workflow. The route of
    a step nobody customized too: Run on a step just opened is Automatic, never "Add at least one cell type"."""
    p = p or {}
    return p.get("route") == "auto" or (p.get("route") is None and strict(p) and not p.get("rules"))


# A rule as the Cell Type Builder writes it (`(CD68+ or CD163+), CD3e-; CD45±`, `CD45-?`): pieces between commas,
# semicolons, brackets, "or" and "and", each a marker and its sign. SCIMAP Pro parses and checks the rule; this
# only lists the panel's markers it names, for the gates a run needs.
_PIECES = re.compile(r"[,;()]|\s+(?:or|and)\s+", re.IGNORECASE)
_SIGNS = ("+/-", "\u00b1", "+", "-", "\u2212")


def _written(rule) -> list:
    """Every marker a written rule names, each with its sign and whether it is marked `?` (only where
    measured): `[(name, sign, optional)]` in the order written."""
    out = []
    for piece in _PIECES.split(str(rule or "")):
        token = piece.strip()
        optional = token.endswith("?")
        token = token.rstrip("?").strip()
        sign = next((x for x in _SIGNS if token.endswith(x)), "")
        name = token[: len(token) - len(sign)].strip().strip('"').strip()
        if name and (name, sign, optional) not in out:
            out.append((name, sign, optional))
    return out


def rule_markers(rule, panel, names=None) -> list:
    """The panel's markers a rule names, each with its sign: `[(marker, sign)]` in the order written. With
    `names` (a `Names`), a name written otherwise than on the panel ("Ki-67") is read as its channel."""
    out = []
    for name, sign, _optional in _written(rule):
        if name not in panel and names is not None:
            name = names.resolve(name)[0]
        if name in panel and (name, sign) not in out:
            out.append((name, sign))
    return out


# -- marker names as written, read as the panel's channels (QA-R5-02) -------------------------------------------


def _fold(text) -> str:
    """A marker name as the panel lookup compares it: case-folded, nothing but letters and digits."""
    return re.sub(r"[^0-9a-z]", "", str(text).casefold())


class Names:
    """Marker names as a person wrote them, read as this panel's channels. Never drops a name: a name is the
    channel spelled so, else the one channel it folds to (case, dashes, spaces: "cd3", "PD-1"), else the one
    channel SCIMAP Pro's marker graph gives the same marker (`catalog.dataset.matchMarkers`: aliases and gene names,
    "Ki-67" -> KI67, "CD3E" -> CD3; the person's own matches count). A name that reads as no channel, or as
    two, is a problem with the closest channels as suggestions; the caller refuses the rule.

    `read` keeps `{written: channel}` for every name read otherwise than written, for the step to say so."""

    def __init__(self, work, matches=None):
        self.panel = [str(m) for m in (work or {}).get("markers") or []]
        self.matches = {str(k): v for k, v in (matches or {}).items()}
        self.read = {}
        self._ids = None
        self._seen = {}

    def _match(self, names) -> dict:
        """`{name: (marker id or None, [option ids])}` from SCIMAP Pro's marker graph; empty without it."""
        if not names:
            return {}
        try:
            from plexora.plugins.scimap.server.adapter import scimappro

            rows = scimappro().catalog.dataset.matchMarkers(list(names)).get("rows") or []
        except Exception:  # noqa: BLE001 - an older SCIMAP Pro: no alias reading, names must fold to a channel
            return {}
        return {str(r.get("channel")): (r.get("id") if r.get("state") == "matched" else None,
                                        [o.get("id") for o in r.get("options") or [] if o.get("id")])
                for r in rows}

    def _panel_ids(self) -> dict:
        """`{channel: marker id}`: SCIMAP Pro's match of each channel, the person's own match first; a channel
        set aside has none."""
        if self._ids is None:
            ids = {ch: found[0] for ch, found in self._match(self.panel).items() if found[0]}
            chosen = {ch: str(v) for ch, v in self.matches.items() if ch in self.panel}
            given = self._match(sorted({v for v in chosen.values() if v not in ("", "not", "not_a_marker", "None")}))
            for ch, v in chosen.items():
                if v in ("", "not", "not_a_marker", "None"):
                    ids.pop(ch, None)
                elif (given.get(v) or (None,))[0]:
                    ids[ch] = given[v][0]
            self._ids = ids
        return self._ids

    def resolve(self, name) -> tuple:
        """`(channel, None)`, or `(None, problem)` saying why the name reads as no single channel."""
        name = str(name).strip()
        if name in self._seen:
            return self._seen[name]
        found = self._resolve(name)
        self._seen[name] = found
        if found[0] and found[0] != name:
            self.read[name] = found[0]
        return found

    def _resolve(self, name) -> tuple:
        if name in self.panel:
            return name, None
        key = _fold(name)
        folded = [ch for ch in self.panel if key and _fold(ch) == key]
        if len(folded) == 1:
            return folded[0], None
        if len(folded) > 1:
            return None, f"{name} could be {_either(folded)}; write one of them."
        ids = self._panel_ids()
        written, options = self._match([name]).get(name, (None, []))
        same = [ch for ch in self.panel if written and ids.get(ch) == written]
        if len(same) == 1:
            return same[0], None
        if len(same) > 1:
            return None, f"{name} could be {_either(same)}; write one of them."
        import difflib

        close = [ch for ch in self.panel if ids.get(ch) in options]
        bare = {_fold(ch): ch for ch in self.panel}
        close += [bare[k] for k in difflib.get_close_matches(key, list(bare), n=3, cutoff=0.6)]
        close = list(dict.fromkeys(close))[:3]
        said = f"{name} is not on this panel"
        return None, said + (f" (closest: {', '.join(close)})." if close else ".")


def _either(channels) -> str:
    return ", ".join(channels[:-1]) + " or " + channels[-1] if len(channels) > 1 else channels[0]


def _markers(values, names, problems, optional=()) -> list:
    """The panel's channels for written names, in order, once each. A name that reads as no single channel is
    a problem (the rule is refused), unless it is marked "only where measured" (`optional`) and is simply not
    on the panel: then it is left out, as the mark says."""
    out = []
    for m in values or []:
        m = str(m).strip()
        if not m:
            continue
        channel, problem = names.resolve(m)
        if problem:
            if not (m in optional and problem.startswith(f"{m} is not on this panel")):
                problems.append(problem)
            continue
        if channel not in out:
            out.append(channel)
    return out


def _refuse(problems):
    """One refusal naming every rule that reads a marker the panel does not give, and why."""
    if problems:
        lines = [f"{who}: {' '.join(dict.fromkeys(said))}" for who, said in problems]
        raise ValueError("Every marker a rule names must be on the panel. " + " ".join(lines))


def clean_rows(rules, work, *, names=None, problems=None) -> list:
    """`[{parent, name, pos, any, neg, may, ifm, kb}]`: named rows, markers on the panel, each parent above.
    A row with no marker is a knowledge-base row (`kb`).

    Every marker a row names is read as a panel channel (`Names`) and kept; a row naming a marker that reads as
    no single channel is refused with the reason and the closest channels (QA-R5-02): a ValueError, or, with
    `problems` (a list), `{row, severity, message}` appended per row and the row left out."""
    names = names or Names(work)
    out, seen, refused = [], set(), []
    for index, rule in enumerate(rules or []):
        if not isinstance(rule, dict):
            continue
        name = str(rule.get("name") or "").strip()[:80]
        if not name:
            continue
        said = []
        optional = {str(m) for m in rule.get("ifm") or []}
        pos = _markers(rule.get("pos"), names, said, optional)
        groups = []
        for g in rule.get("any") or []:
            g = _markers(g if isinstance(g, list) else [g], names, said, optional)
            if g and g not in groups:
                groups.append(g)
        neg = [m for m in _markers(rule.get("neg"), names, said, optional) if m not in pos]
        may = [m for m in _markers(rule.get("may"), names, said) if m not in pos and m not in neg]
        named = set(pos) | {m for g in groups for m in g} | set(neg)
        ifm = [m for m in _markers(rule.get("ifm"), names, []) if m in named]
        # The builder writes a rule as text, which may hold what chip groups cannot (alternatives); it goes to
        # SCIMAP Pro as written, which reads each name itself. Its names are checked against the panel here
        # too, so the gates it needs are known and no name is lost.
        written = str(rule.get("rule") or "").strip()[:600]
        for m, _sign, maybe in _written(written):
            problem = names.resolve(m)[1]
            if problem and not (maybe and problem.startswith(f"{m} is not on this panel")):
                said.append(problem)
        parent = str(rule.get("parent") or "all").strip() or "all"
        if parent != "all" and parent not in seen:
            raise ValueError(f"{name} sits inside {parent}, which is not defined above it.")
        seen.add(name)
        if said:
            refused.append((name, said))
            if problems is not None:
                problems.append({"row": index, "severity": "error", "message": f"{name}: {' '.join(said)}"})
            continue
        row = {"parent": parent, "name": name, "pos": pos, "any": groups, "neg": neg, "may": may,
               "ifm": ifm, "kb": not (pos or groups or neg or written)}
        if written:
            row["rule"] = written
        out.append(row)
    if problems is None:
        _refuse(refused)
    return out


def clean_states(states, work, names, *, read=None, problems=None) -> list:
    """`[{name, pos, neg, on}]`: states with a marker; `on` the types they sit on (empty: any type). `read` is
    the `Names` the rows were read with; a state naming a marker the panel does not give is refused as a row
    is (QA-R5-02)."""
    read = read or Names(work)
    panel = set(read.panel)
    out, refused = [], []
    for index, s in enumerate(states or []):
        if not isinstance(s, dict) or not str(s.get("name") or "").strip():
            continue
        title = str(s["name"]).strip()[:80]
        said = []
        written = str(s.get("rule") or "").strip()[:600]
        for m, _sign, maybe in _written(written):
            problem = read.resolve(m)[1]
            if problem and not (maybe and problem.startswith(f"{m} is not on this panel")):
                said.append(problem)
        named = rule_markers(written, panel, read) if written else []
        pos = _markers(s.get("pos"), read, said) or [m for m, sign in named if sign == "+"]
        neg = _markers(s.get("neg"), read, said) or [m for m, sign in named if sign in ("-", "\u2212")]
        if said:
            refused.append((title, said))
            if problems is not None:
                problems.append({"row": None, "state": index, "severity": "error",
                                 "message": f"{title}: {' '.join(dict.fromkeys(said))}"})
            continue
        if not (pos or neg):
            continue
        on = [str(t) for t in s.get("on") or [] if str(t) in names]
        state = {"name": title, "pos": pos, "neg": [m for m in neg if m not in pos], "on": on}
        if written:
            state["rule"] = written
        out.append(state)
    if problems is None:
        _refuse(refused)
    return out


def read_as(names) -> list:
    """The names read otherwise than written, for the step's settings line: `["Ki-67 as KI67", ...]`."""
    return [f"{k} as {v}" for k, v in (names.read if names is not None else {}).items()]


def gate_problems(rows, states, work, missing, gmm=False) -> list:
    """`{row, severity: "warning", message}` for each row naming a marker with no gate (BEGINNER-R5-04):
    `missing` is `gates.missing`'s `[(marker, image)]`. `gmm`: the person chose GMM gates for them."""
    gone = {}
    for marker, image in missing or ():
        gone.setdefault(marker, []).append(image)
    if not gone:
        return []
    panel = list((work or {}).get("markers") or [])
    out = []
    for index, r in enumerate(rows):
        lacking = [m for m in used([r], (), panel) if m in gone]
        if lacking:
            where = sorted({img for m in lacking for img in gone[m]})
            out.append({"row": index, "severity": "warning",
                        "message": f"{r['name']}: no gate yet for {', '.join(lacking)}"
                                   + (f" in {', '.join(where[:3])}" + (" and more" if len(where) > 3 else "")
                                      if where and where != [None] else "")
                                   + (": GMM fits one." if gmm else ". Set it in Gating, or use GMM gates.")})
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


#: The names the marker-graph engine gives a cell it cannot call, one two types claim, and the suffix of a likely call.
LABELS = {"unknown": "Unknown", "conflict": "Conflict", "likely": " (likely)"}


def context_of(p):
    """The one context SCIMAP Pro reads: the disease when one is set, else the tissue."""
    return p.get("disease") or p.get("tissue") or None


#: The species SCIMAP Pro's marker graph knows (`biocognia_markers.graph.SPECIES`).
SPECIES = ("human", "mouse")


def species_of(p) -> str | None:
    """The species the step's tissue is from (`"human"`, `"mouse"`), or None when none is chosen."""
    s = str((p or {}).get("species") or "").strip().lower()
    return s if s in SPECIES else None


def species_kw(species, *, strict=False) -> dict:
    """`{"species": ...}` for a SCIMAP Pro call, `{}` when none is chosen. A SCIMAP Pro without it reads the
    general states: the builder's reads go on without it; a run (`strict`) is refused, so a mouse panel is
    never called as if it were human without saying so."""
    if not species:
        return {}
    from plexora.plugins.scimap.server import install

    if install.supports("species"):
        return {"species": species}
    if strict:
        raise ValueError(install.why_not("species"))
    return {}


def _given(work, matches) -> dict:
    """The person's matches as `catalog.dataset.markerCoverage(matches=)` takes them: "not" or "" sets a channel aside."""
    channels = [str(c) for c in work.get("markers") or []]
    return {str(ch): ("not_a_marker" if v in (None, "", "not") else str(v)) for ch, v in (matches or {}).items()
            if str(ch) in channels}


def reads_of(cover, given) -> list:
    """The channels a knowledge-base cell type reads (`markerCoverage`'s partition: `used`), less those set
    aside -- not a structural stain (excluded), an unknown name (absent) or one nothing reads (insufficient)."""
    part = (cover.get("markers") or {}).get("partition") or {}
    return [str(ch) for ch, state in part.items() if state == "used" and given.get(str(ch)) != "not_a_marker"]


def auto_reads(work, p) -> list:
    """The channels the Automatic route's calls read (`reads_of`), for this context and the person's matches --
    what the builder warns about (`builder_data`'s `reads`)."""
    given = _given(work, (p or {}).get("matches"))
    channels = [str(c) for c in work.get("markers") or []]
    coverage = getattr(_sm().catalog.dataset, "markerCoverage", None)
    if coverage is None:
        # A SCIMAP Pro without it: every channel not set aside counts as read, so none is gated by GMM unasked.
        return [c for c in channels if given.get(c) != "not_a_marker"]
    cover = coverage(channels, tissue=context_of(p or {}), modality="protein", matches=given or None,
                     **species_kw(species_of(p)))
    return reads_of(cover, given)


def used(rows, states=(), panel=(), names=None) -> list:
    """The markers the rows and states name (each needs a gate); a written rule's markers on the `panel`, each
    name read as its channel with `names` (a `Names`)."""
    out = set()
    panel = set(panel or ())
    for r in rows:
        out |= set(r["pos"]) | {m for g in r["any"] for m in g} | set(r["neg"]) | set(r["may"])
        out |= {m for m, _ in rule_markers(r.get("rule"), panel, names)}
    for s in states:
        out |= set(s["pos"]) | set(s["neg"])
        out |= {m for m, _ in rule_markers(s.get("rule"), panel, names)}
    return sorted(out)


def matched(p, work) -> dict:
    """The person's marker matches (`{channel: marker}`, the Cell Type Builder's Match markers) as
    `sc.phenotype(markers=)`: `{channel: {"target": marker}}`; a channel set aside is left out."""
    panel = set(work.get("markers") or [])
    return {str(ch): {"target": str(v)} for ch, v in ((p or {}).get("matches") or {}).items()
            if str(ch) in panel and v not in (None, "", "not", "not_a_marker")}


def plan_kwargs(p, work, rows, states, label, image, layer) -> dict:
    """The marker-graph engine's arguments (`sc.phenotype`, `tl.autoPhenotype` before 0.1.38): the table as a workflow, or none on the Automatic route (SCIMAP Pro's
    automatic mode as it is); the context (the disease when set, else the tissue); the species; the person's
    matches."""
    kwargs = {"layer": layer, "label": label, "imageId": image, "mode": p.get("mode") or "conservative",
              "recompute": True}
    if not auto(p):
        kwargs["workflow"] = tree(rows, states, kb=p.get("kb") is not False)
    context = context_of(p)
    if context:
        kwargs["tissue"] = str(context)
    kwargs.update(species_kw(species_of(p), strict=True))
    for key, default in LABELS.items():
        if isinstance(p.get(key), str) and p[key] != default and (p[key].strip() or key == "likely"):
            # SCIMAP Pro takes None for "write a likely call with its type's plain name"; "" names two groups alike.
            kwargs[key] = p[key] or None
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


def suggest(work, *, tissue=None, rules=False, species=None) -> list:
    """Rows of the knowledge base's cell types for this panel (`sm.hl.markerGraph.workflow`): one row per type,
    no markers (the knowledge base's own), or with `rules` each written out as its own markers."""
    found = _sm().hl.markerGraph.workflow(list(work.get("markers") or []), tissue=tissue, modality="protein",
                                          form="tree", rules=rules, names="channel", **species_kw(species))
    return rows_from_tree(found)


_MATCHED_BY = {"id": "exact", "alias": "alias", "normalised": "spelling", "gene": "gene name"}


def _match_row(r) -> dict:
    """One `catalog.dataset.matchMarkers` row in the builder's shape: `{ch, st, to, by}` matched, `{ch, st, opts:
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


def builder_data(work, *, tissue=None, disease=None, matches=None, species=None) -> dict:
    """What the Cell Type Builder reads for one step, all from SCIMAP Pro.

    - `match`: `catalog.dataset.matchMarkers` on the panel, one row per channel;
    - `text`: the knowledge base's cell types for this panel and context as workflow text, every type written
      as its own rule (`hl.markerGraph.workflow(form="text", rules=True)`, channel names), with the person's
      matches applied (`markers=`): the builder's starting tree and its reference for what a bare name means;
    - `unresolvable`: `{type name: why}` for the types the panel cannot call;
    - `unused`: `{channel: why}` for the channels no type or state reads.

    `matches` is the person's `{channel: marker name}`; "not" or "" sets a channel aside. One context goes to
    SCIMAP Pro: the disease when one is set, else the tissue; and the species, when one is chosen."""
    sm = _sm()
    channels = list(work.get("markers") or [])
    context = disease or tissue or None
    picked = species_kw(species if species in SPECIES else None)
    rows = [_match_row(r) for r in (sm.catalog.dataset.matchMarkers(channels).get("rows") or [])]
    if matches is None:
        # Before the person has chosen: SCIMAP Pro's closest marker for each channel to check, so the tree
        # holds the types those would give (the builder hides them until the match is confirmed).
        matches = {r["ch"]: r["opts"][0][0] for r in rows if r["st"] == "check" and r.get("opts")}
    given = {str(ch): ("not_a_marker" if v in (None, "", "not") else str(v)) for ch, v in matches.items()
             if str(ch) in channels}
    cover = sm.catalog.dataset.markerCoverage(channels, tissue=context, modality="protein", matches=given or None,
                                              **picked)
    text = sm.hl.markerGraph.workflow(channels, tissue=context, modality="protein", form="text", rules=True,
                                      names="channel", markers=cover.get("markers_given") or None, **picked)
    unresolvable = {u["name"]: (u.get("why") or {}).get("text") or "" for u in
                    ((cover.get("types") or {}).get("unresolvable") or []) if u.get("name")}
    unused = {x["channel"]: "; ".join(x.get("gaps") or []) or "no cell type reads it"
              for x in ((cover.get("markers") or {}).get("insufficient") or [])}
    # Each marker the panel's channels name, with its class (lineage, state, ...): the builder offers state
    # markers when a state is written and lineage markers for a type.
    classes = _marker_classes()
    named = {r.get("to") for r in rows} | {o[0] for r in rows for o in r.get("opts") or []} | set(given.values())
    kb_markers = [[name, [], classes[name]] for name in sorted(x for x in named if x in classes)]
    # `reads`: the channels the Automatic route reads, each needing a gate (`auto_reads`, the run's own check).
    return {"match": rows, "text": text, "unresolvable": unresolvable, "unused": unused, "kbMarkers": kb_markers,
            "reads": reads_of(cover, given),
            "kbStates": kb_states(channels, context, cover.get("markers_given") or None, **picked),
            "papers": papers(channels, context, cover.get("markers_given") or None, **picked)}


#: Papers shown for one cell type; the rest are counted.
PAPERS_SHOWN = 5


def papers(channels, context, given=None, species=None) -> dict:
    """`{type or state name: {"n": papers, "top": [[title, year, link]]}}`: the papers the knowledge base read
    each cell type's markers from, for the markers this panel measures. Ontology records are not papers and
    are left out; a type with none is not listed."""
    try:
        from biocognia_markers import load

        found = _sm().hl.markerGraph.definitions(channels, tissue=context, modality="protein", markers=given,
                                                 **({"species": species} if species else {}))
        data = load().as_data()
    except Exception:  # noqa: BLE001 -- the tree stands without its papers
        return {}

    def by_id(rows):
        return dict(rows) if isinstance(rows, dict) else {r.get("id"): r for r in rows or []}

    def plain(title):
        # PubMed's titles carry markup, some of it escaped twice.
        text = html.unescape(html.unescape(str(title)))
        return re.sub(r"</?(?:sup|sub|i|b|em)>", "", text).rstrip(".")

    evidence, families, states = (by_id(data.get(k)) for k in ("evidence", "families", "states"))
    measured = set((found.get("panel") or {}).get("markers") or {})

    def cited(record):
        seen = {}
        for part, refs in ((record or {}).get("support") or {}).items():
            kind, _, marker = part.partition(":")
            # A type's own anchors on this panel; a state's markers. Where a type sits in the tree cites the
            # ontology, and an anchor the panel lacks says nothing about this panel's cells.
            if kind not in ("anchor", "require", "any_of", "absent") or (kind == "anchor" and marker not in measured):
                continue
            for ref in refs:
                entry = evidence.get(ref) or {}
                source, _, number = str(entry.get("ref") or "").partition(":")
                link = {"PMID": f"https://pubmed.ncbi.nlm.nih.gov/{number}/",
                        "PMCID": f"https://pmc.ncbi.nlm.nih.gov/articles/{number}/"}.get(source)
                if link and entry.get("title"):
                    seen.setdefault(link, [plain(entry["title"]), entry.get("year"), link])
        return list(seen.values())

    out = {}
    measured_states = [s for s in found.get("states") or [] if s.get("status") == "measured"]
    for rows, records in ((found.get("types"), families), (measured_states, states)):
        for row in rows or []:
            record = records.get(row.get("id")) or records.get(f"l:{row.get('id')}")
            listed = cited(record)
            if listed and row.get("name"):
                out[row["name"]] = {"n": len(listed), "top": listed[:PAPERS_SHOWN]}
    return out


def kb_states(channels, context, given=None, species=None) -> list:
    """The knowledge base's states this panel measures (`hl.markerGraph.definitions`, status "measured"), each
    as `{name, rule, on}`: its markers on the panel written as a rule with channel names, and the cell types it
    sits on that the panel measures. The builder draws them under those types; a state on no type it shows
    is not drawn (owner 2026-12-11: show only what can be assigned)."""
    try:
        found = _sm().hl.markerGraph.definitions(channels, tissue=context, modality="protein", markers=given,
                                                 **({"species": species} if species else {}))
    except Exception:  # noqa: BLE001 -- the tree stands without its states
        return []
    panel = (found.get("panel") or {}).get("markers") or {}
    types = {t["id"]: t for t in found.get("types") or [] if t.get("id")}

    def channel(m):
        info = panel.get(m) or {}
        return (info.get("channels") or [None])[0]

    out = []
    for s in found.get("states") or []:
        if s.get("status") != "measured":
            continue
        on = [types[t]["name"] for t in s.get("of") or ()
              if t in types and types[t].get("status") in ("measured", "implied")]
        parts = [f"{c}+" for c in map(channel, s.get("require") or ()) if c]
        for group in s.get("any_of") or ():
            alts = [f"{c}+" for c in map(channel, group) if c]
            if alts:
                parts.append(alts[0] if len(alts) == 1 else "(" + " or ".join(alts) + ")")
        parts += [f"{c}-" for c in map(channel, s.get("absent") or ()) if c]
        if on and parts:
            out.append({"name": s["name"], "rule": ", ".join(parts), "on": on})
    return out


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


def _read(work, p):
    """The table's rows and states with every marker name read as a channel; refused (ValueError) when a rule
    names a marker the panel does not give (QA-R5-02). `(rows, states, names)`."""
    names = Names(work, (p or {}).get("matches"))
    rows = clean_rows((p or {}).get("rules"), work, names=names)
    states = clean_states((p or {}).get("states"), work, {r["name"] for r in rows}, read=names)
    return rows, states, names


def check(work, p, missing=None) -> dict:
    """`sm.hl.markerGraph.checkWorkflow` on the table: `{ok, problems: [{row, severity, message}], mode,
    types: [{row, callable}], read_as}`; `row` is the table's row (0-based), None for the table as a whole.

    A rule naming a marker the panel does not give is an error on its row with the closest channels, and
    SCIMAP Pro is not asked (QA-R5-02); `read_as` lists the names read otherwise than written. `missing`
    (`gates.missing`'s `[(marker, image)]`) adds a warning on each row reading a marker with no gate
    (BEGINNER-R5-04)."""
    names = Names(work, (p or {}).get("matches"))
    problems = []
    rows = clean_rows(p.get("rules"), work, names=names, problems=problems)
    states = clean_states(p.get("states"), work, {r["name"] for r in rows}, read=names, problems=problems)
    if problems:
        return {"ok": False, "problems": problems, "mode": None, "types": [], "read_as": read_as(names)}
    if not rows:
        return {"ok": False, "problems": [], "mode": None, "types": [], "read_as": read_as(names)}
    gated = gate_problems(rows, states, work, missing(used(rows, states, work.get("markers") or (), names)),
                          gmm=p.get("ungated") == "gmm") \
        if missing is not None else []
    out = _sm().hl.markerGraph.checkWorkflow(tree(rows, states, kb=p.get("kb") is not False),
                                             list(work.get("markers") or []), tissue=context_of(p), modality="protein",
                                             **species_kw(species_of(p)))
    index = {r["name"]: i for i, r in enumerate(rows)}
    byId = {t["id"]: t for t in out.get("types") or []}

    def row_of(problem):
        if problem.get("line"):
            return problem["line"] - 1
        t = byId.get(problem.get("type"))
        return index.get(t["name"]) if t else None

    return {"ok": bool(out.get("ok")), "mode": out.get("mode"),
            "problems": [{"row": row_of(x), "severity": x["severity"], "message": x["message"]}
                         for x in out.get("problems") or []] + gated,
            "types": [{"row": (t.get("line") or 0) - 1, "callable": bool(t.get("callable"))}
                      for t in out.get("types") or [] if t.get("line")],
            "read_as": read_as(names)}


def text(work, p) -> str:
    """The table as the workflow text SCIMAP Pro runs (`toWorkflow(fromWorkflow(...), form="text")`)."""
    rows, states, _names = _read(work, p)
    sm = _sm()
    document = sm.hl.markerGraph.fromWorkflow(tree(rows, states, kb=p.get("kb") is not False),
                                              list(work.get("markers") or []), tissue=context_of(p), modality="protein",
                                              **species_kw(species_of(p)))
    return sm.hl.markerGraph.toWorkflow(document, form="text", names="channel")


def read(work, source) -> dict:
    """Rows and states from a workflow's text, a classic gating table (CSV text) or a saved name."""
    import io

    import pandas as pd

    sm = _sm()
    value = source
    if isinstance(source, str) and "\n" in source and source.split("\n", 1)[0].count(",") >= 2:
        value = pd.read_csv(io.StringIO(source))           # a classic gating table
    document = sm.hl.markerGraph.fromWorkflow(value, list(work.get("markers") or []), modality="protein")
    found = sm.hl.markerGraph.toWorkflow(document, form="tree", names="channel")
    rules, states = rows_from_tree(found), states_from_tree(found)
    # SCIMAP Pro reads a name it knows although the panel lacks it (CD2 on a panel without CD2): such a rule is
    # refused here as at Run, never loaded to lose that marker later (QA-R5-02).
    _read(work, {"rules": rules, "states": states})
    return {"rules": rules, "states": states}


def markers(query, limit=12) -> list:
    """Knowledge-base markers close to what a person types, best first (`catalog.dataset.matchMarkers` on the text): the
    builder's marker search. `[[name, other name it matched by or ""]]`."""
    query = str(query or "").strip()[:60]
    if not query:
        return []
    bare = _bare(query)
    # Every marker whose name holds the text, names that start with it first ("CD2": CD2, CD20, CD21, ...);
    # then SCIMAP Pro's own match for what a name does not hold (another name, a spelling: panCK).
    names = sorted((n for n in _marker_classes() if bare in _bare(n)),
                   key=lambda n: (not _bare(n).startswith(bare), len(n), n.lower()))
    row = (_sm().catalog.dataset.matchMarkers([query], limit=limit).get("rows") or [{}])[0]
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
    rows, states, _names = _read(work, p)
    if not rows:
        raise ValueError("Add at least one cell type before saving.")
    return _sm().hl.markerGraph.saveWorkflow(tree(rows, states), name, overwrite=overwrite)


def forget(name) -> None:
    """Delete one saved workflow, by the exact name the library lists. (`workflow.remove` compares names without
    case and punctuation, so of "T cells" and "T-cells" it could delete the other.)"""
    from pathlib import Path

    from biocognia_markers import workflow

    for item in workflow.saved():
        if item["name"] == name:
            Path(item["path"]).unlink(missing_ok=True)
            return
    raise KeyError(f"{name} is not in the library.")


def load(work, name) -> dict:
    return read(work, _sm().hl.markerGraph.loadWorkflow(name))


def requirements(record) -> list:
    """The run's "not met" counts, largest first (`record["requirements"]["not_met"]`), for the result."""
    req = (record or {}).get("requirements") or {}
    return list(req.get("not_met") or [])[:12]
