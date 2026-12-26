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
    "switch": "true or false", "check": "true or false", "rules": "phenotype rules, edited in the Cell Type Builder",
    "mapping": "a mapping {group: new name}", "representation": "a stored representation",
    "layer": "an expression layer", "values": "a list of the column's values", "value": "one of the column's values",
    "category": "one of a column's values", "categories": "a list of a column's values",
    "channels": "a list of channels", "text": "text", "function": "a SCIMAP Pro function, ns.name",
    "arguments": "the function's arguments, {name: value}",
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
    facets its answer depends on (facets.py)."""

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
    _ADDED[entry.id] = entry
    tools.TOOLS[entry.id] = {"call": None, **entry.form}
    tools.CATEGORIES = tuple(
        (key, title, tuple(i for i in ids if i != entry.id) + ((entry.id,) if key == entry.category else ()))
        for key, title, ids in tools.CATEGORIES)
    if entry.category in tools.LIBRARY and not entry.card:
        raise ValueError(f"{entry.id}: a tool of the library needs a card")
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
    return entry


def added(tool_id) -> Registration | None:
    """The registration of a tool that arrived through `register`, else None."""
    return _ADDED.get(tool_id)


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
    if f.get("show_if"):
        out["only_when"] = f["show_if"]
    if f.get("help"):
        out["help"] = f["help"]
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
    from plexora.plugins.scimap.server import views

    family = views.FAMILY.get(tool_id)
    opens = views.DEFAULTS.get(family, ())
    return [{"view": v.id, "name": v.name, "shows": v.hint.replace("{coord_unit}", "px"),
             **({"settings": list(v.controls)} if v.controls else {}),
             **({"opens": True} if v.id in opens else {}),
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
        if tool_id in resultpairs.COMPARED:
            params = {"what": "result", "result": "@label"}
        elif any(g.get("role") in ("labels", "clusters", "neighborhoods", "aggregates") for g in record["gives"]):
            params = {"what": "composition", "source": "@label"}
        elif tool_id == "composition":
            params = {"what": "composition", "source": "@source"}
        elif tool_id == "expression":
            params = {"what": "expression"}
        if params:
            out["between_groups"] = {"tool": "compare", "params": params,
                                     "also": [t for t in graph.downstream(tool_id)
                                              if t in tools.STAT_TOOLS and t != "compare"]}
    return {k: v for k, v in out.items() if v not in (None, [], "")}


@functools.lru_cache(maxsize=None)
def record(tool_id) -> dict:
    """The whole description of a tool; KeyError for a name that is not one."""
    from plexora.plugins.scimap.server import graph, tools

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
BY_HAND = frozenset({"gate", "gating", "regions"})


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

    lines, group = [], None
    for tool_id in offered():
        said = record(tool_id)
        if said.get("group") != group:
            group = said.get("group")
            lines.append(f"[{group or 'Data'}]")
        views = ", ".join(v["view"] for v in said.get("views") or ())
        lines.append(f"{tool_id}: {said['purpose']}" + (f" Views: {views}." if views else "")
                     + (" Set by the person." if tool_id in BY_HAND else ""))
    return "\n".join(lines)


def search(query, limit=8) -> list:
    """The analyses that answer `query`, best first: the notebook's tools, then SCIMAP Pro's other functions, each
    as what it is for and how to run it."""
    import re

    from plexora.plugins.scimap.server import functionstep

    words = {w[:-1] if len(w) > 4 and w.endswith("s") else w
             for w in re.findall(r"[a-z0-9]+", str(query).lower()) if len(w) > 2} - _COMMON_WORDS
    found = []

    def score(name, *texts):
        name = name.lower()
        body = " ".join(str(t) for t in texts if t).lower()
        return sum((4 if w in name else 0) + (1 if w in body else 0) for w in words)

    for tool_id in offered():
        said = record(tool_id)
        synonyms = [s for f in functions(tool_id)[:1] for s in f.get("synonyms") or []]
        points = score(f"{tool_id} {said['name']}", said["purpose"], " ".join(said.get("use_when") or []),
                       " ".join(synonyms))
        if points and tool_id != functionstep.TOOL:
            found.append((points + 1, {"tool": tool_id, "name": said["name"], "purpose": said["purpose"]}))
    for entry in functionstep.listing():
        points = score(f"{entry['key']} {entry['name']}", entry["summary"], entry["find"])
        if points:
            found.append((points, {"tool": functionstep.TOOL, "function": entry["key"], "name": entry["name"],
                                   "purpose": entry["summary"]}))
    found.sort(key=lambda f: -f[0])
    return [entry for _points, entry in found[:max(1, int(limit))]]


_COMMON_WORDS = frozenset(
    "the and for with from that this are how what which does each other between using use cell type kind group "
    "sample".split())


# -- settings, checked before a step is made ----------------------------------------------


def _wrong(f, value) -> str | None:
    kind = f["kind"]
    if f.get("choices") and kind in ("segmented", "select", "choice"):
        allowed = [c[0] for c in f["choices"]]
        if value not in allowed and str(value) not in {str(a) for a in allowed}:
            return f"{f['name']} is one of {', '.join(str(a) for a in allowed)}, not {value!r}"
    if kind in ("slider", "number"):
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
