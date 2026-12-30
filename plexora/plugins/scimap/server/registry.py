"""One registry of analysis tools, read by the notebook and by the assistant.

A notebook tool has one definition: its form and call (`tools.TOOLS`), what it
needs, gives and leads to (`graph.yaml`), how its result is drawn
(`views.CATALOGUE`) and, for its function, SCIMAP Pro's own record
(`registry.json`: the unit its result carries, its methods, when not to use
it). The page draws the form, the sidebar and the plots from those tables.
`record(tool_id)` puts the same tables together as one description, and that
is all the assistant is given: it has no list of tools of its own, so a tool
added to the notebook is a tool the assistant can find, configure, run, draw
and test the day it lands.

    record(id)      purpose, needs, parameters with defaults, views,
                    statistics, what it writes, limits, when not to use it
    index()         one line per tool, for a prompt
    check(id, params)   what is wrong with settings, before a step is made
    problems()      tools whose description is incomplete (a test keeps it empty)

`register(Registration(...))` is how a new tool arrives whole: its form, its
place in the list, its graph record, its views and the function that turns
its settings into a call, in one place. The tools written before it keep
their entries in the tables above; `record` does not tell them apart.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass, field
from typing import Any, Callable

#: What each kind of form field takes, for whoever fills it without the form.
KIND_WORDS = {
    "segmented": "one of the choices", "select": "one of the choices", "choice": "one of the choices",
    "slider": "a number", "number": "a number", "seed": "a whole number",
    "markers": "a list of marker names; leave out for the default markers",
    "marker": "a marker name", "column": "a column name", "columns": "a list of column names",
    "label": "a name for the result; leave out for an automatic one", "toggle": "true or false",
    "switch": "true or false", "check": "true or false", "rules": 'a list of {"name": "T cells", "rule": "CD3+, CD20-"}, with "parent": "T cells" for a kind of a type '
             'listed above it',
    "mapping": "a mapping {group: new name}", "representation": "a stored representation",
    "layer": "an expression layer", "values": "a list of the column's values", "value": "one of the column's values",
    "category": "one of a column's values", "categories": "a list of a column's values",
    "channels": "a list of channels", "text": "text", "function": "a SCIMAP Pro function, ns.name",
    "arguments": "the function's arguments, {name: value}", "code": "Python code, as text",
}


@dataclass(frozen=True)
class Registration:
    """Everything one tool is, in one place.

    `form`: its entry in `tools.TOOLS` (`name, icon, call, summary, fields`,
    and `produces`). `category`: the id of its sidebar group. `graph`: its
    record as graph.yaml writes one (needs, gives, next, not_for, calls).
    `views` and `opens`: its result's views and the ones a step opens on.
    `card`: `{diagram, group, line}`, its card when its group is the library
    (tools.CARDS). `run_label`: the words on its Run button.
    `plan(params, work, document, cell_id)`: the settings as a call, the shape
    `tools.effective` returns. `summarize(eff, path, work)`: the result's
    summary body. `chips(eff, work)`: the settings line. `reads`: the data
    facets its answer depends on (facets.py). A tool that makes no SCIMAP Pro call
    and keeps files of its own with each version has three more (plotstep.py):
    `run(notebook_id, eff, document, work, folder, job)`, and `draw(eff, view)` and
    `export(eff, fmt)`, which show what it kept (`eff["files"]`). One that works its own result
    out and puts it into the data (pystep.py) has `make(notebook_id, eff, document, work, folder, job)`, which works it
    out without touching the data and says in `eff["writes_columns"]` what it will write, then
    `write(notebook_id, eff, document, work, run_id, folder, job)` in place of a SCIMAP Pro call, inside the pending
    write, answering what `adapter.execute` does; and `left(path, was, now)`, after another version was put back."""

    id: str
    form: dict
    category: str
    graph: dict
    views: tuple = ()
    opens: tuple = ()
    card: dict = field(default_factory=dict)
    run_label: str = ""
    plan: Callable | None = None
    summarize: Callable | None = None
    chips: Callable | None = None
    describe: Callable | None = None
    run: Callable | None = None
    draw: Callable | None = None
    export: Callable | None = None
    make: Callable | None = None
    write: Callable | None = None
    left: Callable | None = None
    reads: tuple = ()
    limits: dict = field(default_factory=dict)


_ADDED: dict[str, Registration] = {}


def register(entry: Registration) -> Registration:
    """Add a tool to the notebook, and so to the assistant. Registering an id
    again replaces it (a plugin reloaded in one process)."""
    from plexora.plugins.scimap.server import graph, tools, views

    known = {key for key, _title, _ids in tools.CATEGORIES}
    if entry.category not in known:
        raise ValueError(f"{entry.id}: no tool group {entry.category!r}; one of {sorted(known)}")
    if entry.id in tools.TOOLS and entry.id not in _ADDED:
        raise ValueError(f"{entry.id} is already a notebook tool")
    for key in ("name", "icon", "summary", "fields"):
        if entry.form.get(key) in (None, "") and key != "fields" or key not in entry.form:
            raise ValueError(f"{entry.id}: the form needs {key}")
    if entry.category in tools.LIBRARY and not entry.card:
        raise ValueError(f"{entry.id}: a tool of the library needs a card")
    _ADDED[entry.id] = entry
    tools.TOOLS[entry.id] = {"call": None, **entry.form}
    tools.CATEGORIES = tuple(
        (key, title, tuple(i for i in ids if i != entry.id) + ((entry.id,) if key == entry.category else ()))
        for key, title, ids in tools.CATEGORIES)
    if entry.card:
        tools.CARDS[entry.id] = dict(entry.card)
    if entry.run_label:
        tools.RUN_LABELS[entry.id] = entry.run_label
    if entry.views:
        views.CATALOGUE[entry.id] = tuple(entry.views)
        views.FAMILY[entry.id] = entry.id
        if entry.opens:
            views.DEFAULTS[entry.id] = tuple(entry.opens)
    graph.ADDED[entry.id] = dict(entry.graph)
    graph.load.cache_clear()
    record.cache_clear()
    _shelf.cache_clear()
    return entry


def added(tool_id) -> Registration | None:
    """The registration of a tool that arrived through `register`, else None."""
    return _ADDED.get(tool_id)


def makes(tool_id) -> bool:
    """Whether a step works its own result out and puts it into the data (a Python step), under names only its run tells."""
    entry = _ADDED.get(tool_id)
    return entry is not None and entry.make is not None


# -- one tool, described ---------------------------------------------------------------


def _parameter(f, defaults) -> dict:
    out = {"name": f["name"], "label": f["label"], "takes": KIND_WORDS.get(f["kind"], f["kind"])}
    if f["kind"] in ("column", "columns") and f.get("role"):
        out["takes"] += f" ({str(f['role']).replace('_', ' ')})"
    default = defaults.get(f["name"], f.get("default"))
    if default not in (None, "", [], {}):
        out["default"] = default
    if f.get("choices"):
        out["choices"] = {str(value): word for value, word in f["choices"]}
    for key in ("min", "max", "unit"):
        if f.get(key) is not None:
            out[key] = f[key]
    if f.get("unit") == "px":
        out["unit"] = 'px, or written with its unit: "10 µm"'
    if f.get("show_if"):
        out["only_when"] = f["show_if"]
    if f.get("how") or f.get("help"):
        out["help"] = f.get("how") or f["help"]
    if f.get("display"):
        out["display_only"] = True
    return out


def _needs(record) -> list:
    """The conditions a person's sidebar row is held to, in its words."""
    out = []
    for need in record["needs"]:
        if need["id"] in ("prepared", "valid", "installed"):
            continue
        fix = need.get("fix")
        out.append({"need": need.get("reason") or need["id"].replace("_", " "),
                    **({"first_run": fix} if isinstance(fix, str) else {}),
                    **({"only_when": need["when"]} if need.get("when") else {})})
    return out


def _views(tool_id) -> list:
    from plexora.plugins.scimap.server import lexicon, views

    family = views.FAMILY.get(tool_id)
    opens = views.DEFAULTS.get(family, ())
    return [{"view": v.id, "name": lexicon.fill(v.name), "shows": lexicon.fill(v.hint.replace("{coord_unit}", "px")),
             **({"settings": list(v.controls)} if v.controls else {}),
             **({"opens": True} if v.id in opens else {}),
             **({"function": f"pl.{v.fn}"} if v.fn and v.fn not in views.SCATTER_FNS
                and v.kind not in ("lines", "polar", "rows", "table", "related") else {}),
             **({"cost": v.cost} if v.cost else {})}
            for v in {v.id: v for v in views.CATALOGUE.get(family, ())}.values() if v.id != "overlay"]


def functions(tool_id) -> list:
    """SCIMAP Pro's records for the calls a step makes, its own call first."""
    from plexora.plugins.scimap.server import catalog, graph, tools

    known = catalog.load().get("functions") or {}
    own = (tools.TOOLS[tool_id] or {}).get("call")
    keys = [own] if own else []
    keys += [c["key"] for c in graph.tool(tool_id)["calls"] if c["key"] not in keys]
    return [known[k] for k in keys if k in known]


def _statistics(tool_id, record) -> dict:
    """What a step tests by itself, and how its result is compared between
    groups of samples: the same step a person adds for it."""
    from plexora.plugins.scimap.server import graph, resultpairs, tools

    fields = {f["name"]: f for f in tools.TOOLS[tool_id]["fields"]}
    own = next(iter(functions(tool_id)), {})
    unit = own.get("experimental_unit") or {}
    out = {"evidence": own.get("evidence") or ("summary" if not tools.TOOLS[tool_id].get("call") else None),
           "unit": unit.get("kind")}
    methods = [m["name"] for m in own.get("methods") or [] if tool_id in tools.STAT_TOOLS]
    if methods:
        out["tests"] = methods
    if "replicate" in fields:
        out["replicate"] = "the `replicate` setting: what counts as one sample"
    if tool_id not in tools.STAT_TOOLS:
        params = {}
        # Composition and Marker expression are compared by their shares and means, which every such step has; their
        # per-image results (resultpairs.COMPARED) exist only for some settings.
        if tool_id == "composition":
            params = {"what": "composition", "source": "@source"}
        elif tool_id == "expression":
            params = {"what": "expression"}
        elif tool_id in resultpairs.COMPARED:
            params = {"what": "result", "result": "@label"}
        elif any(g.get("role") in ("labels", "clusters", "neighborhoods", "aggregates") for g in record["gives"]):
            params = {"what": "composition", "source": "@label"}
        if params:
            out["between_groups"] = {"tool": "compare", "params": params,
                                     "also": [t for t in graph.downstream(tool_id)
                                              if t in tools.STAT_TOOLS and t != "compare"]}
    return {k: v for k, v in out.items() if v not in (None, [], "")}


@functools.lru_cache(maxsize=None)
def record(tool_id) -> dict:
    """The whole description of a tool; KeyError for a name that is not one."""
    from plexora.plugins.scimap.server import agentsteps, graph, tools

    form = tools.TOOLS[tool_id]
    edges = graph.tool(tool_id)
    known = functions(tool_id)
    own = known[0] if known and form.get("call") else {}
    defaults = tools.defaults(tool_id)
    entry = _ADDED.get(tool_id)
    out = {
        "tool": tool_id, "name": form["name"], "purpose": form["summary"],
        "group": next((title for _k, title, ids in tools.CATEGORIES if tool_id in ids), None),
        "function": form.get("call"),
        "use_when": list(own.get("use_when") or [])[:3],
        "not_when": [e["reason"] for e in edges["not_for"] if e.get("reason")] + list(own.get("not_when") or [])[:3],
        "needs": _needs(edges),
        "parameters": [_parameter(f, defaults) for f in form["fields"] if tools._taken(f)],
        **({"how": agentsteps.SUBSET_TAKES} if tool_id == "subset" else {}),
        "views": _views(tool_id),
        "statistics": _statistics(tool_id, edges),
        "gives": [{"slot": g["slot"], "what": g["role"]} for g in edges["gives"]],
        "next": [{"tool": e["tool"], "why": e.get("why") or ""} for e in edges["next"]],
        "instead": [{"tool": e["tool"], "why": e.get("why") or ""} for e in edges["alternatives"]],
        "limits": {"runs": "one at a time, in the notebook's queue", "undo": "every run is kept as a version",
                   **({"by_hand": True} if form.get("viewer") or tool_id in BY_HAND else {}),
                   **(entry.limits if entry else {})},
    }
    return {k: v for k, v in out.items() if v not in (None, [], "")}


#: Steps whose settings are a person's own drawing or reading: the assistant opens them, it does not fill them.
BY_HAND = frozenset({"gating", "regions"})
#: Tools with a call of their own, which does more than fill the form (`autogates.py`).
OWN_CALL = {"gate": "scimap_gate"}


def offered() -> list:
    """The tools a step can be made of, in sidebar order."""
    from plexora.plugins.scimap.server import tools

    return [i for _key, _title, ids in tools.CATEGORIES for i in ids
            if i in tools.TOOLS and not tools.TOOLS[i].get("retired") and not tools.TOOLS[i].get("viewer")] \
        + [i for i in ("regions", "subset") if i in tools.TOOLS and not any(i in ids for _k, _t, ids in tools.CATEGORIES)]


def index() -> str:
    """One line per tool, by group: what a conversation is told exists. The
    settings, views and statistics of one come from `record`."""
    from plexora.plugins.scimap.server import tools

    lines, group, shown = [], None, {}
    for tool_id in offered():
        said = record(tool_id)
        if said.get("group") != group:
            group = said.get("group")
            lines.append(f"[{group or 'Data'}]")
        views = ", ".join(v["view"] for v in said.get("views") or ())
        if len(views) > 40:  # a long list is written out once: the index goes with every call the assistant makes
            first = shown.setdefault(views, tool_id)
            views = views if first == tool_id else f"those of {first}"
        lines.append(f"{tool_id}: {said['purpose']}" + (f" Views: {views}." if views else "")
                     + (" Set by the person." if tool_id in BY_HAND else "")
                     + (f" Run it with {OWN_CALL[tool_id]}." if tool_id in OWN_CALL else ""))
    return "\n".join(lines)


_COMMON_WORDS = frozenset(
    "a an and are as at be between by can cell cells did do does each every find for from get group groups has have "
    "how i in into is it its kind kinds many me most my of on or other sample samples show sit than that the their "
    "them there these they this to two type types use using want what when where which who whom why will with you "
    "your".split())

#: What people say, in the words the analyses are described with.
_EVERYDAY = (
    ("next to", "neighbor"), ("beside", "neighbor"), ("adjacent", "neighbor"), ("touch", "neighbor"),
    ("surround", "neighbor"), ("sit together", "neighbor"), ("together", "neighbor"), ("near", "distance"),
    ("close", "distance"), ("far", "distance"), ("percent", "share composition"), ("proportion", "share composition"),
    ("abundan", "share composition"), ("frequency", "share composition"), ("how many", "composition"),
    ("respon", "compare"), ("differ", "compare"), ("versus", "compare"), (" vs", "compare"), ("outcome", "association"),
    ("prognos", "survival"), ("death", "survival"), ("niche", "neighborhood"), ("microenvironment", "neighborhood"),
    ("signal", "communication"), ("ligand", "communication"), ("crosstalk", "communication"),
    ("phenotyp", "cell types names"), ("annotat", "names"), ("artifact", "quality"), ("bad cell", "quality"), ("debris", "quality"), ("batch", "batch correct"),
)


def _words(text) -> list:
    """`text` as the plain words it is searched by: no endings, one spelling of neighbor and tumor."""
    import re

    out = []
    for w in re.findall(r"[a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", str(text)).lower()):
        if w in _COMMON_WORDS or len(w) < 2:
            continue
        w = w.replace("bour", "bor").replace("mour", "mor")
        for end in ("ations", "ation", "ings", "ing", "ies", "ion", "ed", "es", "s", "e"):
            if w.endswith(end) and len(w) - len(end) >= 4:
                w = w[: -len(end)]
                break
        out.append(w)
    return out


@functools.lru_cache(maxsize=1)
def _shelf() -> tuple:
    """`(entries, rarity)`: every analysis with the weight each of its words has, and how telling each word is."""
    import math

    from plexora.plugins.scimap.server import functionstep

    entries = []

    def put(entry, first, *fields):
        weights: dict = {}
        for weight, text in fields:
            for w in _words(text):
                weights[w] = max(weights.get(w, 0), weight)
        entries.append((entry, first, weights))

    for tool_id in offered():
        if tool_id == functionstep.TOOL:
            continue
        said = record(tool_id)
        put({"tool": tool_id, "name": said["name"], "purpose": said["purpose"]}, 1.15,
            (4, f"{tool_id} {said['name']}"), (3, " ".join(s for f in functions(tool_id)[:1]
                                                          for s in f.get("synonyms") or [])),
            (2.5, said["purpose"]), (1, " ".join(said.get("use_when") or [])))
    for entry in functionstep.listing():
        put({"tool": functionstep.TOOL, "function": entry["key"], "name": entry["name"], "purpose": entry["summary"]},
            1.0, (4, f"{entry['key'].split('.')[-1]} {entry['name']}"), (2.5, entry["summary"]), (1, entry["find"]))
    seen: dict = {}
    for _entry, _first, weights in entries:
        for w in weights:
            seen[w] = seen.get(w, 0) + 1
    return tuple(entries), {w: math.log(1 + len(entries) / n) for w, n in seen.items()}


#: Words a tool is looked for by that neither its name nor its function's synonyms hold.
_ALSO = {"prepare": "import load data join", "quality": "qc filter", "cluster": "leiden phenograph unsupervised",
         "umap": "tsne embedding dimensionality reduction", "markers": "differential expression deg top genes volcano",
         "expression": "heatmap violin histogram intensity", "celltypes": "phenotype", "distance": "within microns"}


def find_words(tool_id) -> str:
    """What a tool is also found by in the notebook's list, beside its name and summary: its functions' synonyms and
    the everyday words for it ("niche" for Neighborhood detection)."""
    from plexora.plugins.scimap.server import tools

    name = set(_words(f"{tool_id} {tools.TOOLS[tool_id]['name']}"))
    said = [_ALSO.get(tool_id, "")] + ([] if tool_id == "pca" else
                                       [heard.strip() for heard, meant in _EVERYDAY if set(_words(meant)) & name])
    return " ".join(dict.fromkeys([*said, *(s for f in functions(tool_id)[:1] for s in f.get("synonyms") or [])])).lower()


def search(query, limit=8) -> list:
    """The analyses that answer `query`, best first: the notebook's tools and SCIMAP Pro's other functions, each as
    what it is for and how to run it. A rare word counts for more than one every analysis uses."""
    text = f" {str(query).lower()} "
    asked = dict.fromkeys(_words(query), 1.0)
    for heard, meant in _EVERYDAY:
        if heard in text:
            for w in _words(meant):
                asked.setdefault(w, 0.8)
    if not asked and " type" in text:  # "cell types": every word of it is in most analyses, so alone it means naming them
        asked = dict.fromkeys(_words("cell types from gates, clustering, name groups"), 1.0)
    entries, rarity = _shelf()
    found = []
    for entry, first, weights in entries:
        points = first * sum(share * weights[w] * rarity[w] for w, share in asked.items() if w in weights)
        if points:
            found.append((points, entry))
    if not found:
        return []
    found.sort(key=lambda f: -f[0])
    best = found[0][0]
    # What only shares a passing word with the best answers is left out, not listed under them.
    return [dict(entry) for points, entry in found[:max(1, int(limit))] if points >= best * 0.2]


# -- settings, checked before a step is made ----------------------------------------------


def _wrong(f, value) -> str | None:
    kind = f["kind"]
    if f.get("choices") and kind in ("segmented", "select", "choice"):
        allowed = [c[0] for c in f["choices"]]
        if value not in allowed and str(value) not in {str(a) for a in allowed}:
            return f"{f['name']} is one of {', '.join(str(a) for a in allowed)}, not {value!r}"
    if kind in ("slider", "number"):
        from plexora.plugins.scimap.server import units

        if f.get("unit") == "px" and units.with_unit(value):
            return None  # "10 µm": kept in the data's unit when the step is made (tools.lengths_kept)
        try:
            number = float(value)
        except (TypeError, ValueError):
            return f"{f['name']} is a number, not {value!r}"
        low, high = f.get("min"), f.get("max")
        if (low is not None and number < low) or (high is not None and number > high):
            return f"{f['name']} is between {low} and {high}, not {value}"
    if kind in ("markers", "columns", "channels") and not isinstance(value, (list, tuple)):
        return f"{f['name']} is a list"
    return None


def check(tool_id, params) -> list:
    """What is wrong with `params` for `tool_id`, as sentences; empty when
    nothing is. The form cannot send such settings; a call written by hand or
    by the assistant can."""
    from plexora.plugins.scimap.server import tools

    if tool_id not in tools.TOOLS:
        return [f"There is no tool {tool_id!r}. The tools are: {', '.join(offered())}."]
    fields = {f["name"]: f for f in tools.TOOLS[tool_id]["fields"]}
    out = []
    for name, value in (params or {}).items():
        if name not in fields:
            out.append(f"{tool_id} has no setting {name!r}; it has {', '.join(fields) or 'none'}")
            continue
        if value in (None, "", [], {}):
            continue
        wrong = _wrong(fields[name], value)
        if wrong:
            out.append(wrong)
    return out


# -- a complete description, held by a test -------------------------------------------------


def problems() -> list:
    """Every tool whose description would leave the assistant (or a new
    reader) guessing, as sentences. `tests/test_registry.py` keeps it empty,
    so a tool cannot be added to the notebook half described."""
    from plexora.plugins.scimap.server import graph, tools, views

    out = list(graph.validate())
    for tool_id in offered():
        try:
            said = record(tool_id)
        except KeyError as exc:
            out.append(f"{tool_id}: no {exc} record")
            continue
        if not str(said["purpose"]).strip().endswith("."):
            out.append(f"{tool_id}: its summary is not a sentence")
        for f in tools.TOOLS[tool_id]["fields"]:
            if f["kind"] not in KIND_WORDS:
                out.append(f"{tool_id}.{f['name']}: no words for what a {f['kind']!r} field takes "
                           "(registry.KIND_WORDS)")
        family = views.FAMILY.get(tool_id)
        if family and not views.CATALOGUE.get(family):
            out.append(f"{tool_id}: its views {family!r} are not in views.CATALOGUE")
        if family and not views.DEFAULTS.get(family):
            out.append(f"{tool_id}: no view it opens on (views.DEFAULTS)")
        if not said.get("gives") and tool_id not in ("prepare", "gate") and tools.TOOLS[tool_id].get("call"):
            out.append(f"{tool_id}: graph.yaml does not say what it gives")
    return out


def capabilities_json() -> list[dict[str, Any]]:
    """Every tool's record, for the page and the docs."""
    return [record(t) for t in offered()]
