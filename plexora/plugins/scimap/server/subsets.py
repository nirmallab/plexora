"""The notebook's subsets, as a tree of definitions.

A node is a name and a filter (`expr`, in the form SCIMAP Pro's `tl.subset`
takes: the `{column: rule}` form or an expression). A node keeps the cells of
its parent that meet its own filter; a node with no parent starts from All
cells. A node is only a definition until it is put to use: then it gets a
backing Subset step (`cell`), whose run writes its file and makes it one of
the notebook's data objects (`notebooks.data_list`), and steps can work on it.

    document["subsets"] = {"v": 1, "nodes": [
        {"id", "parent": id | None, "name", "expr", "cell": step id | None,
         "system": True (Measured cells only), "data": "d_valid" (Measured cells only)}]}

A node is read from its **base**: the nearest ancestor that is built, else All
cells -- as a subset of a subset always has been, so a column made on a
subset's own file (its own clustering) is read where it was made. The backing
step's filter is the chain of filters from below its base down to the node,
worked out by the server when it runs (`effective`); the person only ever
edits a node's own filter.

Subset steps from before the tree become nodes when the notebook is read
(`ensure`): parent from the data they ran on, filter from their conditions.
Nothing is written until the tree is first changed.
"""

from __future__ import annotations

import copy
import json
import re
import secrets

VERSION = 1

#: Measured cells: Prepare's data without the cells it flagged, as a node of
#: the tree that cannot be edited.
VALID_NODE = "s_valid"

#: The most nodes a tree holds; a guard against a runaway page, not a design limit.
MAX_NODES = 400

#: Rule keys of an `obs` condition, of a marker condition and of a polygon.
OBS_KEYS = ("obs", "in", "not", "min", "max", "contains", "missing")
MARKER_KEYS = ("marker", "layer", "min", "max")
POLYGON_KEYS = ("polygon", "image", "imageId", "x", "y")
#: Words a column cannot be called in the `{column: rule}` form.
RESERVED = ("all", "any", "not", "obs", "marker", "polygon")


# -- reading the tree --------------------------------------------------------


def new_id() -> str:
    return "s_" + secrets.token_hex(4)


def ensure(document) -> dict:
    """The tree as stored, plus a node for each Subset step from before the
    tree and for Measured cells. In memory only; idempotent."""
    from plexora.plugins.scimap.server import notebooks, validate

    stored = document.get("subsets") if isinstance(document.get("subsets"), dict) else {}
    nodes = [dict(n) for n in stored.get("nodes") or [] if isinstance(n, dict) and n.get("id")]
    by_id = {n["id"]: n for n in nodes}
    cells = {c["id"]: c for c in document.get("cells") or []}
    # A node whose step was deleted is a definition again.
    for node in nodes:
        if node.get("cell") and node["cell"] not in cells:
            node["cell"] = None
    valid = notebooks.data_object(document, validate.VALID_ID)
    if valid is not None and VALID_NODE not in by_id:
        node = {"id": VALID_NODE, "parent": None, "name": valid.get("name") or validate.VALID_NAME,
                "expr": {validate.FLAG_COLUMN: ["keep"]}, "cell": None, "system": True,
                "data": validate.VALID_ID}
        nodes.insert(0, node)
        by_id[VALID_NODE] = node
    elif valid is None and VALID_NODE in by_id:
        # Prepare keeps every cell now: its children move up to All cells.
        for node in nodes:
            if node.get("parent") == VALID_NODE:
                node["parent"] = None
        nodes = [n for n in nodes if n["id"] != VALID_NODE]
        by_id.pop(VALID_NODE, None)
    linked = {n.get("cell") for n in nodes if n.get("cell")}
    by_data = {}
    for node in nodes:
        data = data_id_of_node(document, node)
        if data:
            by_data[data] = node["id"]
    # Subset steps with no node, in the order they stand in the notebook, so
    # one made from another finds its parent.
    for cell in document.get("cells") or []:
        if cell.get("tool") != "subset" or cell["id"] in linked:
            continue
        params = cell.get("params") or {}
        if params.get("node") and params["node"] in by_id:
            by_id[params["node"]]["cell"] = cell["id"]
            continue
        source = cell.get("data_id") or notebooks.MAIN
        node = {"id": params.get("node") or f"s_{cell['id']}",
                "parent": by_data.get(source) if source != notebooks.MAIN else None,
                "name": str(params.get("name") or "Subset")[:60],
                "expr": params.get("where") or None, "cell": cell["id"]}
        nodes.append(node)
        by_id[node["id"]] = node
        by_data[f"d_{cell['id']}"] = node["id"]
    return {"v": VERSION, "nodes": nodes}


def nodes_of(document) -> list:
    return ensure(document)["nodes"]


def find(nodes, node_id):
    return next((n for n in nodes if n["id"] == node_id), None)


def path_of(nodes, node_id) -> list:
    """The nodes from the top of the tree down to `node_id`, both included."""
    by_id = {n["id"]: n for n in nodes}
    out, seen = [], set()
    current = by_id.get(node_id)
    while current is not None and current["id"] not in seen:
        seen.add(current["id"])
        out.append(current)
        current = by_id.get(current.get("parent"))
    return list(reversed(out))


def children_of(nodes, node_id) -> list:
    return [n for n in nodes if n.get("parent") == node_id]


def descendants_of(nodes, node_id) -> list:
    out, todo = [], [node_id]
    while todo:
        current = todo.pop()
        for child in children_of(nodes, current):
            out.append(child)
            todo.append(child["id"])
    return out


def data_id_of_node(document, node) -> str | None:
    """The data object a node's file is, when it has one."""
    if node.get("data"):
        return node["data"]
    if node.get("cell"):
        return f"d_{node['cell']}"
    return None


def built(document, node) -> dict | None:
    """The node's data object, when its file was made."""
    from plexora.plugins.scimap.server import notebooks

    data_id = data_id_of_node(document, node)
    if not data_id:
        return None
    found = notebooks.data_object(document, data_id)
    return found if found and found.get("path") else None


def base_of(document, nodes, node_id) -> tuple:
    """`(data_id, base node id)`: where a node is read from -- its nearest
    built ancestor, else All cells (`main`, None)."""
    from plexora.plugins.scimap.server import notebooks

    chain = path_of(nodes, node_id)[:-1]
    for ancestor in reversed(chain):
        if built(document, ancestor) is not None:
            return data_id_of_node(document, ancestor), ancestor["id"]
    return notebooks.MAIN, None


def as_built(document, nodes, node) -> bool:
    """Whether a built node's file holds what the tree `nodes` says it keeps: the filters down to it are the ones
    it was built with. A build from before the tree has no record of them, and is taken as it is."""
    from plexora.plugins.scimap.server import lineage

    cell = next((c for c in document.get("cells") or [] if c["id"] == node.get("cell")), None)
    shown = lineage.shown_run(cell) if cell else None
    recorded = (((shown or {}).get("effective") or {}).get("data") or {}).get("chain")
    return recorded is None or _same(chain_of(nodes, node["id"]), recorded)


def counting_base(document, nodes, node_id) -> tuple:
    """`(data_id, passed over)`: where a node is counted from -- the nearest built ancestor whose file is still
    what the tree says (`as_built`), else All cells. A parent edited since it was built is passed over, so the
    subsets below it are counted on the cells it keeps now; `passed over` is the nearest such one, or None."""
    from plexora.plugins.scimap.server import notebooks

    over = None
    for ancestor in reversed(path_of(nodes, node_id)[:-1]):
        if built(document, ancestor) is None:
            continue
        if as_built(document, nodes, ancestor):
            return data_id_of_node(document, ancestor), over
        over = over or ancestor
    return notebooks.MAIN, over


# -- filters -------------------------------------------------------------------


def is_expression(expr) -> bool:
    """Whether `expr` is an expression rather than the `{column: rule}` form
    (the test SCIMAP Pro's `tl._where.isExpression` makes)."""
    if not isinstance(expr, dict) or not expr:
        return False
    keys = set(expr)
    if len(keys) == 1:
        (key,) = keys
        value = expr[key]
        if key in ("all", "any"):
            return isinstance(value, (list, tuple)) and all(isinstance(v, dict) for v in value)
        if key == "not":
            return is_expression(value)
    return leaf_kind(expr) is not None


def leaf_kind(node) -> str | None:
    keys = set(node)
    if isinstance(node.get("obs"), str) and keys - {"obs"} and keys <= set(OBS_KEYS):
        return "obs"
    if (isinstance(node.get("marker"), str) and keys <= set(MARKER_KEYS)
            and ("min" in keys or "max" in keys)):
        return "marker"
    if isinstance(node.get("polygon"), (list, tuple)) and keys <= set(POLYGON_KEYS):
        return "polygon"
    return None


def across_pieces(where, work, document=None):
    """`where` with every image Separate samples split into pieces read as the image and its pieces (owner,
    2026-12-17: tissue pieces must reach subsets made before they were found). An `imageid` rule names the
    pieces too, and a shape drawn on the whole image becomes one shape per piece (a piece keeps the image's
    positions). Either form; what the person wrote is stored as written, and read this way when it runs."""
    split = {}
    # A subset's own file keeps no record of the split; the notebook's working record does.
    pieces = (work or {}).get("image_pieces") or ((document or {}).get("working") or {}).get("image_pieces") or {}
    for piece, parent in pieces.items():
        split.setdefault(str(parent), []).append(str(piece))
    if not split or not where or not isinstance(where, dict):
        return where
    column = (work or {}).get("image_column") or "imageid"

    def names(values):
        out = []
        for value in values if isinstance(values, (list, tuple)) else [values]:
            for name in [value, *sorted(split.get(str(value), ()))]:
                if name not in out:
                    out.append(name)
        return out

    def read(node):
        if not isinstance(node, dict):
            return node
        kind = leaf_kind(node)
        if kind == "polygon":
            image = node.get("image")
            if image is not None and str(image) in split:
                return {"any": [{**node, "image": piece} for piece in sorted(split[str(image)])]}
            return node
        if kind == "obs":
            if node.get("obs") != column:
                return node
            return {**node, **{k: names(node[k]) for k in ("in", "not") if node.get(k) is not None}}
        if kind == "marker":
            return node
        out = dict(node)
        for key in ("all", "any"):
            if isinstance(out.get(key), (list, tuple)):
                out[key] = [read(x) for x in out[key]]
        if isinstance(out.get("not"), dict):
            out["not"] = read(out["not"])
        return out

    if is_expression(where):
        return read(where)
    out = dict(where)
    rule = out.get(column)
    if isinstance(rule, (list, tuple)):
        out[column] = names(rule)
    elif isinstance(rule, dict):
        out[column] = {**rule, **{k: names(rule[k]) for k in ("in", "not") if rule.get(k)}}
    elif rule not in (None, ""):
        out[column] = names([rule])
    return out


def as_expression(expr) -> dict | None:
    """Either form as an expression (the `{column: rule}` form as an `all` of
    `obs` leaves); None for no filter."""
    if not expr:
        return None
    if is_expression(expr):
        return expr
    if not isinstance(expr, dict):
        raise ValueError("A filter is a dict.")
    leaves = []
    for column, rule in expr.items():
        if isinstance(rule, dict):
            leaves.append({"obs": str(column), **rule} if rule else {"obs": str(column), "not": []})
        else:
            leaves.append({"obs": str(column), "in": list(rule) if isinstance(rule, (list, tuple))
                           else [rule]})
    return leaves[0] if len(leaves) == 1 else {"all": leaves}


def check(expr, path="filter"):
    """The shape of a filter, checked enough to store it; what the data holds
    is SCIMAP Pro's to check when it is read."""
    if expr is None:
        return
    if not isinstance(expr, dict):
        raise ValueError(f"{path}: a filter is a dict.")
    if not expr:
        return
    if not is_expression(expr):
        for column, rule in expr.items():
            if isinstance(rule, dict) and set(rule) - {"in", "not", "min", "max"}:
                raise ValueError(f"{path}: a condition on {column} takes in, not, min or max.")
        return
    if set(expr) in ({"all"}, {"any"}):
        (key,) = expr
        for i, child in enumerate(expr[key]):
            if not is_expression(child):
                raise ValueError(f"{path}.{key}[{i}]: not a condition.")
            check(child, f"{path}.{key}[{i}]")
    elif set(expr) == {"not"}:
        check(expr["not"], f"{path}.not")
    elif leaf_kind(expr) == "polygon":
        points = expr["polygon"]
        if len(points) < 3 or any(not isinstance(p, (list, tuple)) or len(p) != 2 for p in points):
            raise ValueError(f"{path}: a drawn shape needs at least three points.")
        if len(points) > 2000:
            raise ValueError(f"{path}: a drawn shape holds at most 2,000 points.")
    if len(json.dumps(expr, default=str)) > 200_000:
        raise ValueError(f"{path}: the filter is too large to keep.")


def combine(exprs) -> dict | None:
    """Every filter of `exprs` at once, nested `all`s flattened."""
    members = []
    for expr in exprs:
        expression = as_expression(expr)
        if expression is None:
            continue
        if set(expression) == {"all"}:
            members.extend(expression["all"])
        else:
            members.append(expression)
    if not members:
        return None
    return members[0] if len(members) == 1 else {"all": members}


def flat(expr):
    """`expr` in the `{column: rule}` form when it can be written so (an
    `all` of plain conditions on different columns), else `expr` itself.
    The form Subset steps have always stored, which QC's leave-out, the
    guides and agents read."""
    expression = as_expression(expr)
    if expression is None:
        return None
    members = expression["all"] if set(expression) == {"all"} else [expression]
    out = {}
    for member in members:
        if leaf_kind(member) != "obs" or set(member) - {"obs", "in", "not", "min", "max"}:
            return expression
        column = member["obs"]
        if column in out or column in RESERVED:
            return expression
        rule = {k: v for k, v in member.items() if k != "obs"}
        if set(rule) == {"in"}:
            out[column] = list(rule["in"]) if isinstance(rule["in"], (list, tuple)) else [rule["in"]]
        elif rule == {"not": []}:
            out[column] = {}
        else:
            out[column] = rule
    return out


def effective(document, nodes, node_id) -> dict | None:
    """A node's filter read from its base: the filters from just below the
    base down to the node, at once, in the stored form (`flat`)."""
    _, base = base_of(document, nodes, node_id)
    chain = path_of(nodes, node_id)
    if base is not None:
        chain = chain[[n["id"] for n in chain].index(base) + 1:]
    return flat(combine(n.get("expr") for n in chain))


def markers_of(nodes, node_id) -> list | None:
    """The markers a node keeps: those every node on its path keeps (None: all)."""
    kept = None
    for node in path_of(nodes, node_id):
        if node.get("markers") is None:
            continue
        mine = [str(m) for m in node["markers"]]
        kept = mine if kept is None else [m for m in kept if m in set(mine)]
    return kept


def chain_of(nodes, node_id) -> list:
    """Every filter from the top of the tree down to the node, as recorded with
    a build: a change to any of them outdates the build."""
    return [as_expression(n.get("expr")) for n in path_of(nodes, node_id)]


def reads(expr) -> list:
    """`obs:<column>` and `marker:<layer>:<name>` tokens a filter reads, once each."""
    out = []

    def walk(node):
        if set(node) in ({"all"}, {"any"}):
            for child in next(iter(node.values())):
                walk(child)
        elif set(node) == {"not"}:
            walk(node["not"])
        else:
            kind = leaf_kind(node)
            if kind == "obs":
                tokens = [f"obs:{node['obs']}"]
            elif kind == "marker":
                layer = node.get("layer") if node.get("layer") not in (None, "X") else "X"
                tokens = [f"marker:{layer}:{node['marker']}"]
            else:
                tokens = [f"obs:{c}" for c in (node.get("imageId"), node.get("x"), node.get("y")) if c]
            for token in tokens:
                if token not in out:
                    out.append(token)

    expression = as_expression(expr)
    if expression is not None:
        walk(expression)
    return out


def columns_read(expr) -> list:
    """The obs columns a filter reads."""
    return [t.split(":", 1)[1] for t in reads(expr) if t.startswith("obs:")]


# -- words -----------------------------------------------------------------------


def _number(value) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    # Two decimals at most, three figures under 1, as the page says it: the filter keeps the exact value.
    if number != number or abs(number) in (float("inf"),):
        return f"{number:g}"
    said = f"{number:.2f}" if abs(number) >= 1 else f"{float(f'{number:.3g}'):.12f}"
    return said.rstrip("0").rstrip(".") or "0"


def _values(values, limit=3) -> str:
    values = [str(v) for v in (values if isinstance(values, (list, tuple)) else [values])]
    if len(values) <= limit + 1:   # one name more takes no more room than "1 more"
        return " or ".join(values) if len(values) <= 2 else ", ".join(values[:-1]) + " or " + values[-1]
    return ", ".join(values[:limit]) + f" or {len(values) - limit} more"


def _range(name, node) -> str:
    low, high = node.get("min"), node.get("max")
    if low is not None and high is not None:
        return f"{name} {_number(low)} to {_number(high)}"
    if low is not None:
        return f"{name} ≥ {_number(low)}"
    return f"{name} ≤ {_number(high)}"


def words(expr, *, gated=None) -> str:
    """A filter in a few plain words: "phenotype is CD8 T, PD1 ≥ 2.5"."""
    expression = as_expression(expr)
    if expression is None:
        return "Every cell"
    return _words(expression, gated or "gated", top=True)


#: Where `pp.rescale` puts every gate on the gated layer: at or above is positive.
GATE_AT = 0.5


def is_gate(node, gated="gated") -> bool:
    """Whether a condition is "positive by its gate": the gated layer at or
    above 0.5 (its `not` is "negative by its gate")."""
    return (isinstance(node, dict) and leaf_kind(node) == "marker" and node.get("layer") == gated
            and set(node) == {"marker", "layer", "min"} and float(node["min"]) == GATE_AT)


def _words(node, gated, top=False) -> str:
    if set(node) == {"all"}:
        parts = [_words(child, gated) for child in node["all"]]
        return ", ".join(parts) if top else "(" + ", ".join(parts) + ")" if len(parts) > 1 else parts[0]
    if set(node) == {"any"}:
        parts = [_words(child, gated) for child in node["any"]]
        return " or ".join(parts) if top or len(parts) == 1 else "(" + " or ".join(parts) + ")"
    if set(node) == {"not"}:
        inner = node["not"]
        if is_gate(inner, gated):
            return f"{inner['marker']}−"
        return "not " + _words(inner, gated)
    kind = leaf_kind(node)
    if kind == "marker":
        name = node["marker"]
        if is_gate(node, gated):
            return f"{name}+"
        layer = node.get("layer")
        return _range(name + (f" ({layer})" if layer not in (None, "X") else ""), node)
    if kind == "polygon":
        return "drawn on the map" + (f" ({node['image']})" if node.get("image") is not None else "")
    column = node.get("obs", "?")
    parts = []
    if node.get("in") is not None:
        parts.append(f"{column} is {_values(node['in'])}")
    if node.get("not"):
        parts.append(f"{column} is not {_values(node['not'])}")
    if node.get("min") is not None or node.get("max") is not None:
        parts.append(_range(column, node))
    if node.get("contains") not in (None, ""):
        parts.append(f"{column} contains “{node['contains']}”")
    if node.get("missing") is True:
        parts.append(f"{column} has no value")
    elif node.get("missing") is False:
        parts.append(f"{column} has a value")
    return ", ".join(parts) or f"{column}: any value"


# -- changing the tree -------------------------------------------------------------


def normalise(document, given, *, strict=True) -> list:
    """The page's tree, checked against the notebook's: ids unique, parents
    known, no cycle, Measured cells as it is, and each node's step link kept
    from the notebook (the page cannot make one). `strict` also refuses to
    drop a built node that steps work on (a save, not a count)."""
    if not isinstance(given, list):
        raise ValueError("The subsets could not be read.")
    if len(given) > MAX_NODES:
        raise ValueError(f"A notebook holds at most {MAX_NODES} subsets.")
    current = {n["id"]: n for n in nodes_of(document)}
    out, seen = [], set()
    for raw in given:
        if not isinstance(raw, dict) or not raw.get("id"):
            raise ValueError("A subset has no id.")
        node_id = str(raw["id"])[:40]
        if not re.fullmatch(r"[A-Za-z0-9_\-]+", node_id):
            raise ValueError("A subset's id is letters, digits, - and _.")
        if node_id in seen:
            raise ValueError(f"Two subsets share the id {node_id}.")
        seen.add(node_id)
        existing = current.get(node_id) or {}
        if existing.get("system"):
            out.append({**existing})
            continue
        if raw.get("system"):
            raise ValueError("Measured cells is made by Prepare.")
        expr = raw.get("expr") or None
        check(expr, f"{raw.get('name') or node_id}")
        name = re.sub(r"\s+", " ", str(raw.get("name") or "").strip())[:60] or "Subset"
        node = {"id": node_id, "parent": raw.get("parent") or None, "name": name,
                "expr": copy.deepcopy(expr), "cell": existing.get("cell")}
        markers = raw.get("markers")
        if markers is not None:
            if not isinstance(markers, list) or not markers:
                raise ValueError(f"{name}: keep at least one marker, or all of them.")
            node["markers"] = list(dict.fromkeys(str(m) for m in markers))[:20000]
        if isinstance(raw.get("note"), dict):
            node["note"] = {k: v for k, v in raw["note"].items() if isinstance(k, str)}
        out.append(node)
    for node in current.values():
        if node.get("system") and node["id"] not in seen:
            out.insert(0, {**node})
            seen.add(node["id"])
    ids = {n["id"] for n in out}
    for node in out:
        if node.get("parent") is not None and node["parent"] not in ids:
            raise ValueError(f"{node['name']}'s parent is not in the tree.")
    for node in out:
        if len(path_of(out, node["id"])) > 64 or any(
                n["id"] == node["id"] for n in path_of(out, node.get("parent"))):
            raise ValueError(f"{node['name']} would be its own ancestor.")
    # A node that is built keeps its step: dropping it would strand the steps working on it.
    for node_id, node in current.items():
        if strict and node.get("cell") and node_id not in ids:
            users = users_of(document, node)
            if users:
                raise ValueError(f"{len(users)} step{'s' if len(users) != 1 else ''} work on "
                                 f"{node['name']}; switch {'them' if len(users) != 1 else 'it'} "
                                 "to other data first.")
    return out


def users_of(document, node) -> list:
    """The steps working on a node's data. Not counted: a Subset step (a subset below, which the tree itself
    shows and which reads from wherever its parent is), and Gate on the data (a page that is never run and goes
    where the data in use goes)."""
    data_id = data_id_of_node(document, node)
    if not data_id:
        return []
    return [c for c in document.get("cells") or []
            if c.get("data_id") == data_id and c["id"] != node.get("cell")
            and not (c.get("tool") in ("subset", "gate") and not c.get("job_id"))]


def save(document, nodes) -> None:
    """Store the tree, and drop the steps of built nodes no longer in it."""
    keep = {n.get("cell") for n in nodes if n.get("cell")}
    before = nodes_of(document)
    gone = {n.get("cell") for n in before if n.get("cell")} - keep
    document["subsets"] = {"v": VERSION, "nodes": nodes}
    for cell in document.get("cells") or []:
        if cell["id"] in keep:
            node = next(n for n in nodes if n.get("cell") == cell["id"])
            cell["params"] = {**(cell.get("params") or {}), "node": node["id"], "name": node["name"]}
    if gone:
        _move_off(document, before, nodes, gone)
        document["cells"] = [c for c in document.get("cells") or [] if c["id"] not in gone]
        document["data"] = [d for d in document.get("data") or []
                            if not (isinstance(d, dict) and d.get("cell_id") in gone)]


def _move_off(document, before, nodes, gone) -> None:
    """What stood on the data of a removed subset (the steps of `gone`) stands on the nearest subset above it
    that is still there and built, else on All cells: the data in use, Gate on the data, and the Subset steps of
    the subsets that moved up."""
    from plexora.plugins.scimap.server import notebooks

    kept = {n["id"] for n in nodes}
    onto = {}
    for node in before:
        if node.get("cell") not in gone:
            continue
        above = next((a for a in reversed(path_of(before, node["id"])[:-1])
                      if a["id"] in kept and built(document, a) is not None), None)
        onto[f"d_{node['cell']}"] = data_id_of_node(document, above) if above else notebooks.MAIN
    for cell in document.get("cells") or []:
        if cell.get("data_id") in onto:
            cell["data_id"] = onto[cell["data_id"]]
    if document.get("data_current") in onto:
        document["data_current"] = onto[document["data_current"]]
    if document.get("data_pending") in onto:
        document.pop("data_pending", None)


def status(document, node) -> str:
    """`lazy` (a definition), `unsaved` (built in the notebook's folder),
    `saved` (written where the person chose). Running and out of date are the
    step's own states, which the page reads from the step."""
    found = built(document, node)
    if found is None:
        return "lazy"
    return "saved" if found.get("saved") else "unsaved"


def view(document) -> dict:
    """The tree for the page: each node with its words, status and data."""
    from plexora.plugins.scimap.server import tools

    nodes = nodes_of(document)
    gated = tools.GATED_LAYER
    out = []
    for node in nodes:
        found = built(document, node)
        kept = markers_of(nodes, node["id"])
        entry = {**node, "words": words(node.get("expr"), gated=gated), "status": status(document, node),
                 "kept_markers": kept,
                 "data_id": data_id_of_node(document, node) if found else None,
                 "n_cells": (found or {}).get("n_cells"), "path": (found or {}).get("path"),
                 "users": len(users_of(document, node)) if found else 0,
                 "base": base_of(document, nodes, node["id"])[0]}
        out.append(entry)
    from plexora.plugins.scimap.server import install

    # Whether this SCIMAP Pro counts a tree (0.1.35): without it the Subset step's own form stays.
    return {"v": VERSION, "nodes": out, "tree": install.supports("subset_tree"),
            "why": "" if install.supports("subset_tree") else install.why_not("subset_tree")}


# -- counting ---------------------------------------------------------------------

#: Bytes of read columns SCIMAP Pro keeps between counts of an unchanged file.
CACHE_BYTES = 256 << 20


def evaluate(notebook_id, given, *, selected=None, describe=None) -> tuple:
    """`(meta, arrays)`: every node of the page's tree counted, the selected
    node's cells as packed bits over All cells' rows, and the summaries asked.

    Each node is counted on its base's file (`counting_base`), one `tl.subsetTree`
    call per base; a node whose base is a built subset has its cells put back
    into All cells' rows through that file's `source_row`. Nothing is built
    and nothing is written."""
    from plexora.plugins.scimap.server import install, notebooks, store
    from plexora.plugins.scimap.server.adapter import RunError

    if not install.supports("subset_tree"):
        raise RunError("not_available", install.why_not("subset_tree"))
    document = store.load(notebook_id)
    nodes = normalise(document, given, strict=False)
    main = notebooks.work_of(document)
    if not main.get("exists"):
        raise RunError("precondition_missing", "Prepare the data first.")
    total = int(main.get("n_cells") or 0)
    groups = {}
    over = {}   # node id -> the edited parent whose file, now out of date, was passed over
    for node in nodes:
        base, over[node["id"]] = counting_base(document, nodes, node["id"])
        groups.setdefault(base, []).append(node)
    asked = []
    for item in describe or []:
        if not isinstance(item, dict) or not (item.get("obs") or item.get("marker")):
            continue
        target = find(nodes, item.get("node")) if item.get("node") else None
        if target is not None and built(document, target) is not None and as_built(document, nodes, target):
            base, node = data_id_of_node(document, target), None
        elif target is not None:
            base, node = counting_base(document, nodes, target["id"])[0], target["id"]
        else:
            base, node = notebooks.MAIN, None
        groups.setdefault(base, [])
        asked.append((base, {**{k: item[k] for k in ("obs", "marker", "layer", "bins", "maxCategories") if k in item},
                             "node": node}))
    out = {"total": total, "nodes": {}, "describe": [None] * len(asked), "selected": selected,
           "stamp": main.get("mtime")}
    arrays = []
    for base, members in groups.items():
        work = main if base == notebooks.MAIN else notebooks.work_of(document, base)
        ids = {n["id"] for n in members}
        tree = [{"id": n["id"], "parent": n.get("parent") if n.get("parent") in ids else None,
                 "where": across_pieces(n.get("expr"), work, document) or None} for n in members]
        tree = _ordered(tree)
        wanted = [selected] if selected in ids else []
        items = [(i, spec) for i, (b, spec) in enumerate(asked) if b == base]
        if not work.get("exists"):
            name = (notebooks.data_object(document, base) or {}).get("name") or "its parent"
            for n in members:
                out["nodes"][n["id"]] = {"kept": None, "ofParent": None, "share": None, "base": base,
                                         "error": f"Make {name} again to count this."}
            continue
        found = _count(notebooks, work, tree, wanted, [spec for _, spec in items])
        for key, entry in (found.get("nodes") or {}).items():
            if entry.get("error") and over.get(key):
                # It reads something only the edited parent's file has (a label made on it).
                entry = {**entry, "error": f"Make {over[key]['name']} again to count this."}
            out["nodes"][key] = {**entry, "base": base}
        for (index, _), summary in zip(items, found.get("describe") or []):
            out["describe"][index] = summary
        if wanted and selected in (found.get("masks") or {}):
            packed = found["masks"][selected]
            if base != notebooks.MAIN:
                packed = _to_main(document, notebooks, base, packed, int(work.get("n_cells") or 0), total)
            if packed is not None:
                arrays.append(("mask", packed))
    out["has_mask"] = bool(arrays)
    out["fullest"] = _fullest_image(main, arrays[0][1], total) if arrays else None
    return out, arrays


def _fullest_image(work, packed, total):
    """The image with the most of the selected cells, for the map to open on; None with one image or no cell."""
    import numpy as np

    from plexora.plugins.scimap.server import embedding, notebooks

    if len(work.get("images") or []) < 2:
        return None
    try:
        with notebooks._reading(work["path"]):
            names, codes = embedding.categorical_codes(work["path"], work.get("image_column") or "imageid")
    except (OSError, KeyError, ValueError):
        return None
    kept = np.unpackbits(np.asarray(packed, dtype=np.uint8), bitorder="little", count=total).astype(bool)
    if len(codes) != total:
        return None
    on = np.asarray(codes)[kept]
    on = on[(on >= 0) & (on < len(names))]
    return str(names[int(np.bincount(on.astype(np.int64)).argmax())]) if len(on) else None


def _ordered(tree) -> list:
    """Parents before children, as `tl.subsetTree` reads them."""
    by_id = {n["id"]: n for n in tree}
    out, placed = [], set()

    def place(node):
        if node["id"] in placed:
            return
        if node["parent"] is not None and node["parent"] in by_id:
            place(by_id[node["parent"]])
        placed.add(node["id"])
        out.append(node)

    for node in tree:
        place(node)
    return out


def _count(notebooks, work, tree, masks, describe) -> dict:
    from plexora.plugins.scimap.server import errors
    from plexora.plugins.scimap.server.adapter import RunError, scimappro, stream_mode

    sm = scimappro()
    try:
        with notebooks._reading(work["path"]):
            return sm.tl.subsetTree(str(work["path"]), tree, masks=masks, describe=describe,
                                    onError="report", cacheBytes=CACHE_BYTES, streamData=stream_mode(),
                                    verbose=False, progress=False)
    except RunError:
        raise
    except Exception as exc:  # noqa: BLE001 -- a count that cannot be made is said, never a 500
        raise errors.translate(exc) from exc


_rows_cache: dict = {}


def _source_rows(notebooks, path) -> "object":
    """A subset file's `source_row`: each cell's row in the data it was made from."""
    import os

    import numpy as np

    stamp = (path, os.path.getmtime(path), os.path.getsize(path))
    found = _rows_cache.get(path)
    if found is not None and found[0] == stamp:
        return found[1]
    from scimappro._store import openTable

    with notebooks._reading(path):
        table = openTable(path, path="", writable=False)
        try:
            rows = np.asarray(table.obsValues("source_row"), dtype=np.int64)
        finally:
            table.close()
    if len(_rows_cache) > 16:
        _rows_cache.clear()
    _rows_cache[path] = (stamp, rows)
    return rows


def _to_main(document, notebooks, data_id, packed, n_here, total):
    """Packed bits over a subset's rows, as packed bits over All cells' rows,
    through each file's `source_row` back to All cells. None when a file
    along the way has no `source_row`."""
    import numpy as np

    mask = np.unpackbits(np.asarray(packed, dtype=np.uint8), bitorder="little", count=n_here).astype(bool)
    rows = np.flatnonzero(mask)
    current, seen = data_id, set()
    while current and current != notebooks.MAIN and current not in seen:
        seen.add(current)
        obj = notebooks.data_object(document, current)
        if obj is None or not obj.get("path"):
            return None
        try:
            source = _source_rows(notebooks, obj["path"])
        except (OSError, KeyError, ValueError):
            return None
        rows = source[rows]
        current = obj.get("source") or notebooks.MAIN
    out = np.zeros(total, dtype=bool)
    rows = rows[(rows >= 0) & (rows < total)]
    out[rows] = True
    return np.packbits(out, bitorder="little")


# -- a build against the tree now ---------------------------------------------------


def _same(a, b) -> bool:
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def unchanged(document, skip=None) -> dict:
    """`{cell_id: {token key: stamp}}` of the built subsets whose columns were written again and which would keep the
    very same cells, with the same values in those columns: they and every step on them stay current. A region drawn
    in the stroma left every result on the tumor out of date, and rebuilding it threw them away."""
    from plexora.plugins.scimap.server import lineage, notebooks

    out = {}
    for cell in document.get("cells") or []:
        if cell.get("tool") != "subset" or cell["id"] == skip or lineage.stale(cell):
            continue
        shown = lineage.shown_run(cell)
        lin = (shown or {}).get("lineage") or {}
        if not lin.get("recorded") or changed(document, cell, shown):
            continue
        sections = lineage.workspace_sections(lin.get("file")) or {}
        accepted = cell.get("accepted") or {}
        moved = {}
        for token in lin.get("reads") or []:
            now = (sections.get(lineage._sec(token)) or {}).get("stamp")  # noqa: SLF001
            at = lineage.token_key(lin, token)
            if token.get("stamp") and now and now != token["stamp"] and accepted.get(at) != now:
                moved[at] = (token, now)
        if not moved or any(token["slot"] != "obs" for token, _now in moved.values()):
            continue
        effective = shown.get("effective") or {}
        try:
            work = notebooks.work_of(document, cell.get("data_id") or notebooks.MAIN)
            same = _same_cells(notebooks, work, (effective.get("data") or {}).get("path"),
                               (effective.get("kwargs") or {}).get("where"), [t["name"] for t, _now in moved.values()])
        except Exception:  # noqa: BLE001 -- not known to be the same: out of date, as it always was
            continue
        if same:
            out[cell["id"]] = {at: now for at, (_token, now) in moved.items()}
    return out


def _same_cells(notebooks, work, path, where, columns) -> bool:
    """Whether `where` keeps, of the data as it is now, exactly the cells a subset's file holds, and `columns` read the
    same in both."""
    import os

    import numpy as np
    from scimappro._store import openTable

    if not path or not where or not os.path.isfile(path) or not work.get("exists"):
        return False
    held = _source_rows(notebooks, path)
    found = _count(notebooks, work, [{"id": "it", "parent": None, "where": where}], ["it"], [])
    packed = (found.get("masks") or {}).get("it")
    if packed is None:
        return False
    kept = np.flatnonzero(np.unpackbits(np.asarray(packed, dtype=np.uint8), bitorder="little", count=int(work["n_cells"])))
    if len(kept) != len(held) or not np.array_equal(np.sort(held), kept):
        return False

    def values(file):
        with notebooks._reading(file):
            table = openTable(file, path="", writable=False)
            try:
                return [np.asarray(table.obsValues(c)).astype(str) for c in columns]
            finally:
                table.close()

    return all(np.array_equal(a[held], b) for a, b in zip(values(str(work["path"])), values(path)))


def node_of_cell(document, cell) -> dict | None:
    nodes = nodes_of(document)
    wanted = (cell.get("params") or {}).get("node")
    return (find(nodes, wanted) if wanted else None) or next(
        (n for n in nodes if n.get("cell") == cell["id"]), None)


def changed(document, cell, shown) -> dict | None:
    """Why a built subset no longer matches the tree, or None. Derived, never
    stored: putting a filter back as it was makes the build current again.

    A build recorded with its chain is judged on the whole chain; one from
    before the tree, on its own filter only (its parent's file is judged by
    the usual rule)."""
    nodes = nodes_of(document)
    node = node_of_cell(document, cell)
    if node is None or shown is None:
        return None
    data = ((shown.get("effective") or {}).get("data") or {})
    recorded = data.get("chain")
    kept = markers_of(nodes, node["id"])
    if recorded is not None and sorted(data.get("markers") or []) != sorted(kept or []):
        return {"reason": f"The markers {node['name']} keeps changed."}
    if recorded is None:
        before = (shown.get("params") or {}).get("where")
        if before is None or _same(as_expression(before), as_expression(node.get("expr"))):
            return None
        return {"reason": f"The filter of {node['name']} changed."}
    now = chain_of(nodes, node["id"])
    if _same(now, recorded):
        return None
    path = path_of(nodes, node["id"])
    if len(now) != len(recorded):
        return {"reason": f"{node['name']} moved in the tree."}
    for was, is_, ancestor in zip(recorded, now, path):
        if not _same(was, is_):
            if ancestor["id"] == node["id"]:
                return {"reason": f"The filter of {node['name']} changed."}
            return {"reason": f"The filter of {ancestor['name']}, above {node['name']}, changed."}
    return {"reason": f"{node['name']} moved in the tree."}
