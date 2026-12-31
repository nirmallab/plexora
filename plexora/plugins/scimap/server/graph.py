"""The notebook's dependency graph: what each step needs, uses and gives.

`graph.yaml` holds the records (proposal A2, plan 4.1-4.3); this module loads
and checks them, and answers from them:

- `evaluate(ctx)`: per tool `available | blocked | not_applicable`, with the
  reasons and the fixes;
- `availability(tool_id, ctx)`: the sidebar's `{enabled, reason, link}`.
  `tools.availability` is a shim over it, and a parity test holds the two to
  the same words;
- `downstream(tool_id)`: the tools that read what it gives, computed from
  `gives` x `needs/uses`, never written by hand;
- `recommend(ctx, after=cell)`: repairs first, then the `next` edges that
  hold, then the counts recipe order;
- `matrix()`: SCIMAP Pro's 141 functions, each with its class, what it
  requires and which functions give it
  (`python -m plexora.plugins.scimap.server.graph --matrix`).

Conditions reuse `guide.evaluate` for the kinds it has (layer, obsm, images,
column roles, mode) and add their own (prepared, valid, function, supports,
rna, obsp, uns, coords, markers, gates, replicates, fact). The `tool` kind is
refused: a tool's availability cannot depend on another's.
"""

from __future__ import annotations

import copy
import functools
import json
import sys
from pathlib import Path

PATH = Path(__file__).with_name("graph.yaml")

STATES = ("available", "blocked", "not_applicable")

#: Condition kinds a graph record may use.
KINDS = frozenset({"all", "any", "not", "prepared", "valid", "function", "supports", "rna", "layer", "obsm",
                   "obsp", "uns", "coords", "role", "markers", "gates", "images", "replicates", "fact", "mode",
                   "masks"})

#: Which column roles each role a need names accepts (the same sets as `tools.columns_for`).
ROLE_GROUPS = {"labels": {"labels", "clusters", "neighborhoods", "regions", "aggregates", "custom"},
               "clusters_first": {"clusters", "neighborhoods", "labels"},
               "samples": {"samples"}, "regions": {"regions"}, "clusters": {"clusters"},
               "neighborhoods": {"neighborhoods"}, "areas": {"regions", "neighborhoods", "aggregates"}}


# -- loading ---------------------------------------------------------------------


def _yaml(path=PATH) -> dict:
    import yaml

    return yaml.safe_load(Path(path).read_text()) or {}


#: The records of tools that arrived through `registry.register`, beside graph.yaml's.
ADDED: dict = {}


def _raw() -> dict:
    raw = _yaml()
    return {**raw, "tools": {**(raw.get("tools") or {}), **ADDED}} if ADDED else raw


@functools.lru_cache(maxsize=1)
def load() -> dict:
    """The graph, checked and expanded: each tool's `needs` opens with the
    common ones (prepared, valid, installed), with `@call` resolved."""
    raw = _raw()
    problems = validate(raw)
    if problems:
        raise ValueError("graph.yaml: " + "; ".join(problems[:10]))
    return _expand(raw)


def _expand(raw) -> dict:
    from plexora.plugins.scimap.server import facets, tools

    out = {"version": raw.get("version"), "tools": {}, "functions": raw.get("functions") or {}}
    for tool_id, record in (raw.get("tools") or {}).items():
        record = copy.deepcopy(record)
        call = (tools.TOOLS.get(tool_id) or {}).get("call")
        needs = []
        if not record.get("standalone"):
            for need in copy.deepcopy(raw.get("common") or []):
                if need["if"].get("function") == "@call":
                    if not call:
                        continue
                    need["if"] = {"function": call}
                needs.append(need)
        for need in needs + list(record.get("needs") or []):
            fix = need.get("fix")
            need.setdefault("link", fix if isinstance(fix, str) else None)
            need.setdefault("covers", [])
        record["needs"] = needs + list(record.get("needs") or [])
        record["calls"] = [c if isinstance(c, dict) else {"key": c} for c in record.get("calls") or []]
        record["reads"] = list(facets.reads(tool_id))
        for key in ("uses", "gives", "next", "alternatives", "not_for"):
            record[key] = list(record.get(key) or [])
        record["waives"] = dict(record.get("waives") or {})
        out["tools"][tool_id] = record
    return out


def _conditions(cond):
    """Every `{kind: arg}` inside a condition."""
    if isinstance(cond, bool) or cond is None:
        return
    if not isinstance(cond, dict) or len(cond) != 1:
        yield {"?": cond}
        return
    (kind, arg), = cond.items()
    yield {kind: arg}
    if kind in ("all", "any"):
        for item in arg or []:
            yield from _conditions(item)
    elif kind == "not":
        yield from _conditions(arg)


def validate(raw=None) -> list:
    """What is wrong with the records, as sentences (empty: nothing)."""
    from plexora.plugins.scimap.server import tools

    raw = _raw() if raw is None else raw
    problems = []
    records = raw.get("tools") or {}
    for tool_id in tools.TOOLS:
        if tool_id not in records:
            problems.append(f"{tool_id} has no record")
    for tool_id, record in records.items():
        if tool_id not in tools.TOOLS:
            problems.append(f"{tool_id} is not a tool")
            continue
        seen = set()
        for need in record.get("needs") or []:
            if not need.get("id") or need["id"] in seen:
                problems.append(f"{tool_id}: a need without a unique id")
            seen.add(need.get("id"))
            if "if" not in need:
                problems.append(f"{tool_id}.{need.get('id')}: no condition")
            if not need.get("fix"):
                problems.append(f"{tool_id}.{need.get('id')}: no fix")
            elif isinstance(need["fix"], str) and need["fix"] not in tools.TOOLS:
                problems.append(f"{tool_id}.{need.get('id')}: fix {need['fix']} is not a tool")
        conds = [n.get("if") for n in record.get("needs") or []] + [n.get("when") for n in record.get("needs") or []]
        conds += [e.get("when") for key in ("next", "alternatives", "not_for", "uses") for e in record.get(key) or []]
        for cond in conds:
            for each in _conditions(cond):
                (kind, _arg), = each.items()
                if kind == "tool":
                    problems.append(f"{tool_id}: the tool kind is not allowed in a graph condition")
                elif kind not in KINDS:
                    problems.append(f"{tool_id}: unknown condition {kind!r}")
        for key, field in (("next", "tool"), ("alternatives", "tool"), ("not_for", "instead")):
            for edge in record.get(key) or []:
                if edge.get(field) and edge[field] not in tools.TOOLS:
                    problems.append(f"{tool_id}.{key}: {edge[field]} is not a tool")
        for give in record.get("gives") or []:
            if not give.get("slot") or not give.get("role"):
                problems.append(f"{tool_id}: a gives entry needs a slot and a role")
    for need in raw.get("common") or []:
        if not need.get("fix"):
            problems.append(f"common.{need.get('id')}: no fix")
    return problems


def tool(tool_id) -> dict:
    return load()["tools"][tool_id]


# -- conditions --------------------------------------------------------------------


class Context:
    """What the conditions read: the notebook, the data a new step starts on,
    and lazily the column roles."""

    def __init__(self, document, work, status=None):
        self.document = document or {}
        self.work = work or {}
        self.status = status or {}
        self._roles = None

    @property
    def roles(self) -> dict:
        if self._roles is None:
            from plexora.plugins.scimap.server import tools

            self._roles = tools.column_roles(self.document, self.work)
        return self._roles

    @property
    def mode(self):
        return self.work.get("data_mode")

    def n_images(self) -> int:
        return len(self.work.get("images") or [])

    def markers(self) -> list:
        return list(self.work.get("markers") or [])


def holds(cond, ctx, tool_id=None) -> tuple:
    """`(truth, words)`: whether `cond` holds, and the condition's own words
    when it does not (a validation title, an install reason, a sample count)."""
    if cond is None or isinstance(cond, bool):
        return cond is not False, ""
    (kind, arg), = cond.items()
    if kind == "all":
        for item in arg:
            ok, words = holds(item, ctx, tool_id)
            if not ok:
                return False, words
        return True, ""
    if kind == "any":
        words = ""
        for item in arg:
            ok, said = holds(item, ctx, tool_id)
            if ok:
                return True, ""
            words = words or said
        return False, words
    if kind == "not":
        return (not holds(arg, ctx, tool_id)[0]), ""
    if kind == "prepared":
        return bool(ctx.work.get("exists")) == bool(arg), ""
    if kind == "valid":
        from plexora.plugins.scimap.server import validate

        why = validate.blocked(ctx.document, ctx.work, tool_id)
        return (not why) == bool(arg), why
    if kind == "function":
        from plexora.plugins.scimap.server import install

        keys = [arg] if isinstance(arg, str) else list(arg)
        return all(install.has_function(k) for k in keys), ""
    if kind == "supports":
        from plexora.plugins.scimap.server import install

        return install.supports(arg), install.why_not(arg)
    if kind == "rna":
        from plexora.plugins.scimap.server import tools

        return tools._rna(ctx.work) == bool(arg), ""
    if kind in ("layer", "obsm", "images", "mode"):
        from plexora.plugins.scimap.server import guide

        return guide.evaluate({kind: arg}, ctx)[0], ""
    if kind == "role":
        from plexora.plugins.scimap.server import guide

        return guide.evaluate({"column": {"role": arg}}, ctx)[0], ""
    if kind in ("obsp", "uns"):
        return arg in (ctx.work.get(kind) or []), ""
    if kind == "coords":
        names = {c.get("name") for c in ctx.work.get("columns") or []}
        x, y = ctx.work.get("x_column") or "X_centroid", ctx.work.get("y_column") or "Y_centroid"
        return ({x, y} <= names) == bool(arg), ""
    if kind == "markers":
        return bool(ctx.work.get("markers")) == bool(arg), ""
    if kind == "gates":
        from plexora.plugins.scimap.server import gates

        return (gates.any_set(ctx.document) if int((arg or {}).get("min", 1)) >= 1 else True), ""
    if kind == "replicates":
        from plexora.plugins.scimap.server import tools

        why = tools.too_few_samples(ctx.document, tools.columns_for("samples", ctx.roles, ctx.work))
        return (not why) == bool(arg), why
    if kind == "masks":
        # An image of the data with its picture and cell mask on this machine (polar.masked_images).
        from plexora.plugins.scimap.server import polar

        return polar.any_masked(ctx.document, ctx.work) == bool(arg), ""
    if kind == "fact":
        facts = ctx.work.get("facts") or {}
        return all(facts.get(k) == v for k, v in (arg or {}).items()), ""
    return False, ""


def _applies(need, ctx, tool_id) -> bool:
    return "when" not in need or holds(need["when"], ctx, tool_id)[0]


def blocking(tool_id, ctx, first=False) -> list:
    """The needs of `tool_id` that do not hold, in order, each
    `{id, reason, fix, link}`. `first`: stop at the first."""
    out = []
    for need in tool(tool_id)["needs"]:
        if not _applies(need, ctx, tool_id):
            continue
        ok, words = holds(need["if"], ctx, tool_id)
        if ok:
            continue
        out.append({"id": need["id"], "reason": need.get("reason") or words or "",
                    "fix": need["fix"], "link": need.get("link")})
        if first:
            break
    return out


def not_for(tool_id, ctx) -> dict | None:
    """The first `not_for` entry that holds for this data, or None."""
    for entry in tool(tool_id)["not_for"]:
        if holds(entry.get("when"), ctx, tool_id)[0]:
            return entry
    return None


def evaluate(ctx, tool_ids=None) -> dict:
    """`{tool: {state, reasons, fixes}}`: `not_applicable` when the data is
    one the tool is not for, `blocked` when a need does not hold (every block
    carries a fix), else `available`."""
    out = {}
    for tool_id in tool_ids or load()["tools"]:
        off = not_for(tool_id, ctx)
        if off:
            out[tool_id] = {"state": "not_applicable", "reasons": [off.get("reason") or ""],
                            "fixes": [off["instead"]] if off.get("instead") else []}
            continue
        blocks = blocking(tool_id, ctx)
        if blocks:
            out[tool_id] = {"state": "blocked", "reasons": [b["reason"] for b in blocks],
                            "fixes": [b["fix"] for b in blocks], "needs": [b["id"] for b in blocks]}
        else:
            out[tool_id] = {"state": "available", "reasons": [], "fixes": []}
    return out


def offer(tool_id, ctx) -> dict:
    """C2 (UX-10, UX-11): what a sidebar row says beyond `availability`:
    `not_for` `{reason, instead}` when the data is one the tool is not for
    (the row folds at the foot of the list), and `fix` for the first need
    that does not hold: `{tool, need}` when a step unlocks it, `{text, need}`
    when only something outside the notebook does."""
    out = {}
    off = not_for(tool_id, ctx)
    if off:
        out["not_for"] = {"reason": off.get("reason") or "", "instead": off.get("instead")}
    found = blocking(tool_id, ctx, first=True)
    if found:
        fix = found[0]["fix"]
        if isinstance(fix, str):
            out["fix"] = {"tool": fix, "need": found[0]["id"]}
        elif isinstance(fix, dict) and fix.get("text"):
            out["fix"] = {"text": fix["text"], "need": found[0]["id"]}
    return out


def availability(tool_id, ctx) -> dict:
    """The sidebar's `{enabled, reason, link}` for a tool that is installed
    and is not Prepare or Gating: the first need that does not hold."""
    found = blocking(tool_id, ctx, first=True)
    if found:
        return {"enabled": False, "reason": found[0]["reason"], "link": found[0]["link"]}
    return {"enabled": True, "reason": "", "link": None}


# -- relations -----------------------------------------------------------------------


def _need_slots(record) -> list:
    """What a tool reads, as `(kind, name)` pairs: roles and slots from its
    needs and uses."""
    found = []
    for item in list(record["needs"]) + list(record["uses"]):
        cond = item.get("if") if "if" in item else None
        if "slot" in item:
            found.append(("slot", item["slot"]))
        if "role" in item:
            found.append(("role", item["role"]))
        for each in _conditions(cond):
            (kind, arg), = each.items()
            if kind == "role":
                found.append(("role", arg))
            elif kind == "layer":
                found.append(("slot", f"layers:{arg}"))
            elif kind in ("obsm", "obsp", "uns"):
                found.append(("slot", f"{kind}:{arg}"))
            elif kind == "gates":
                found.append(("slot", "gates"))
            elif kind == "prepared":
                found.append(("slot", "data"))
    return found


def _gives_matches(give, wanted) -> bool:
    kind, name = wanted
    if kind == "role":
        return give.get("role") in ROLE_GROUPS.get(name, {name})
    return give.get("slot") == name or (name == "gates" and give.get("role") == "gates")


def downstream(tool_id) -> list:
    """The tools that need or use what `tool_id` gives, in graph order."""
    gives = tool(tool_id)["gives"]
    out = []
    for other, record in load()["tools"].items():
        if other == tool_id:
            continue
        wanted = _need_slots(record)
        if any(_gives_matches(g, w) for g in gives for w in wanted):
            out.append(other)
    return out


def _edge_params(edge, after) -> dict | None:
    """A `next` edge's settings for the step it adds, "@label" read as the result column of the step `after`
    (its shown run's). None when the edge has none, or a value cannot be read."""
    params = edge.get("params")
    if not isinstance(params, dict) or not params:
        return None
    run = (after or {}).get("run") or {}
    if run.get("status") != "done":
        run = run.get("previous") or {}
    label = (run.get("effective") or {}).get("label")
    out = {k: (label if v == "@label" else v) for k, v in params.items()}
    return out if all(v not in (None, "") for v in out.values()) else None


def one_kind(ctx, cell) -> bool:
    """Whether a Subset step keeps the cells of one cell type or cluster."""
    made = next((d for d in ctx.document.get("data") or [] if isinstance(d, dict) and d.get("cell_id") == cell["id"]), {})
    where = made.get("where") if isinstance(made.get("where"), dict) else {}
    pairs = [(where.get("obs"), where.get("in"))] if "obs" in where else list(where.items())
    return any(ctx.roles.get(column) in ("labels", "clusters") and isinstance(kept, (list, tuple)) and len(kept) == 1
               for column, kept in pairs)


def recommend(ctx, after=None, derived=None, states=None, said=None) -> list:
    """What to do next, ranked: `[{kind, tool, cell?, why}]`.

    Repairs first (`derived`: `{cell_id: {state, cause}}`, the steps that are
    out of date or need fixing), then the `next` edges of the step `after`
    whose `when` holds and whose tool is available, then SCIMAP Pro's recipe
    order on counts data (with `after`, the recipe's steps after that one).

    `states` is `evaluate(ctx)` and `said` SCIMAP Pro's advice for the data,
    when the caller already has them: a page asks once for every step, not
    once per step (WP39)."""
    out, seen = [], set()
    cells = {c["id"]: c for c in ctx.document.get("cells") or []}
    for cell_id, worded in (derived or {}).items():
        if (worded or {}).get("state") in ("outdated", "needs_fixing") and cell_id in cells:
            out.append({"kind": "repair", "cell": cell_id, "tool": cells[cell_id]["tool"],
                        "why": worded.get("cause") or ""})
    if states is None:
        states = evaluate(ctx)
    if after is not None:
        for edge in tool(after["tool"])["next"]:
            if not holds(edge.get("when"), ctx, edge["tool"])[0]:
                continue
            if edge.get("one_kind") is not None and edge["one_kind"] != one_kind(ctx, after):
                continue
            if states.get(edge["tool"], {}).get("state") == "available" and edge["tool"] not in seen:
                seen.add(edge["tool"])
                params = _edge_params(edge, after)
                out.append({"kind": "next", "tool": edge["tool"], "why": edge.get("why") or "",
                            "ask": edge.get("ask") or tool(edge["tool"]).get("ask"),
                            **({"params": params} if params else {})})
    from plexora.plugins.scimap.server import tools

    if tools._rna(ctx.work):
        from plexora.plugins.scimap.server import modes

        if said is None:
            try:
                said = modes.advice(ctx.document, ctx.work)
            except Exception:  # noqa: BLE001 -- no recipe, no recipe order
                said = {}
        done = {c.get("tool") for c in ctx.document.get("cells") or []
                if (c.get("run") or {}).get("status") == "done"}
        order = []
        for steps in (((said or {}).get("recipe") or {}).get("plans") or {}).values():
            for step in steps or []:
                tool_id = modes.FUNCTIONS.get((step or {}).get("function"))
                if tool_id and tool_id not in order:
                    order.append(tool_id)
        if after is not None and after.get("tool") in order:
            order = order[order.index(after["tool"]) + 1:]
        for tool_id in order:
            if tool_id not in done and tool_id not in seen \
                    and states.get(tool_id, {}).get("state") == "available":
                seen.add(tool_id)
                out.append({"kind": "recipe", "tool": tool_id, "why": "The standard workflow for this data.",
                            "ask": tool(tool_id).get("ask")})
    return out


# -- SCIMAP Pro's functions -----------------------------------------------------------


def classification() -> dict:
    """`{function: (class, detail)}` for every function graph.yaml classifies;
    a function listed twice is reported by `tests/test_graph_registry.py`."""
    functions = load()["functions"]
    out = {}
    for key, tool_id in (functions.get("steps") or {}).items():
        out[key] = ("step", tool_id)
    for key, why in (functions.get("support") or {}).items():
        out[key] = ("support", why)
    for key in functions.get("views") or []:
        out[key] = ("view", "")
    for why, keys in (functions.get("not_offered") or {}).items():
        for key in keys:
            out[key] = ("not_offered", why)
    for tool_id, record in ADDED.items():    # a tool that came through the registry says what it calls itself
        for key in record.get("calls") or []:
            out.setdefault(key, ("step", tool_id))
    return out


def _slot(kind, name) -> str:
    return f"{'layers' if kind == 'layer' else kind}:{name}"


def _output_slot(spec) -> str:
    spec = str(spec).lstrip("~")
    kind, _, name = spec.partition(":")
    return _slot(kind, name)


def matrix(registry=None) -> list:
    """One row per SCIMAP Pro function: `{function, ns, class, detail,
    requires, gives, given_by}`. `given_by` names, per required slot, the
    functions whose outputs give it (templated names match any)."""
    if registry is None:
        from scimappro.catalog import registry as _registry

        registry = _registry.load()
    functions = registry.get("functions") or registry
    classes = classification()
    gives = {}
    for key, record in functions.items():
        for out in record.get("outputs") or []:
            gives.setdefault(_output_slot(out.get("spec") or ""), []).append(key)
    rows = []
    for key in sorted(functions):
        record = functions[key]
        needed = []
        for kind, names in (record.get("requires") or {}).items():
            if kind in ("notes", "requiredParams", "extras", "data"):
                continue
            needed += [_slot(kind, n) for n in names or []]
        # Only a function that names the slot gives it; a templated output
        # (`obs:{label}`) gives whatever its caller names, which is an argument.
        given_by = {slot: sorted(set(gives.get(slot) or []) - {key}) for slot in needed}
        klass, detail = classes.get(key, ("unclassified", ""))
        rows.append({"function": key, "ns": record.get("ns") or key.split(".")[0], "class": klass,
                     "detail": detail, "requires": needed,
                     "gives": [_output_slot(o.get("spec") or "") for o in record.get("outputs") or []],
                     "given_by": given_by})
    return rows


def matrix_text(rows=None) -> str:
    rows = matrix() if rows is None else rows
    lines = ["| Function | Class | Requires | Given by | Gives |", "|---|---|---|---|---|"]
    for row in rows:
        req = ", ".join(row["requires"]) or "-"
        by = "; ".join(f"{s}: {', '.join(fs[:4]) or 'argument / data'}" for s, fs in row["given_by"].items()) or "-"
        klass = row["class"] + (f" ({row['detail']})" if row["class"] == "step" else "")
        lines.append(f"| {row['function']} | {klass} | {req} | {by} | {', '.join(row['gives']) or '-'} |")
    return "\n".join(lines)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--check" in argv:
        problems = validate()
        print("\n".join(problems) or "graph.yaml is consistent")
        return 1 if problems else 0
    if "--matrix" in argv:
        rows = matrix()
        print(json.dumps(rows, indent=1) if "--json" in argv else matrix_text(rows))
        return 0
    print("usage: python -m plexora.plugins.scimap.server.graph --matrix [--json] | --check")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
