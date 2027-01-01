"""What a person or a model calls a thing, read as what this data calls it: markers, cell types, columns and the values
in them.

"PDL1", "Keratin", "CD8 T cells" and "cell types" are PD-L1, Pan-CK, CD8 T cell and `celltypes` here. A name that is one
thing in the data and written another way is read as it; one that could be two, or none, is refused with the names there
are. No analysis runs on a name nothing in the data has: a setting left out in silence answered another question
(2026-12-30: two markers that were not in the panel, and the plot showed every marker).

Markers are read by BioCognia's marker graph and cell types by the Cell Ontology, both SCIMAP Pro's: nothing about a
marker or a cell type is written here. Every setting of every analysis says what it holds (`tools.TOOLS`, `kind` and
`of`), so one reader serves them all.
"""

from __future__ import annotations

import difflib
import functools
import re

from plexora.plugins.scimap.server.adapter import RunError

#: Names a refusal lists.
LISTED = 60
#: The roles whose column says what a cell is, most telling first: where a value is looked for when no column is named.
_SAYS_WHAT = ("labels", "clusters", "neighborhoods", "aggregates", "regions", "custom", "states", "traits")
_MARKER_KINDS = ("markers", "channels")


def _refuse(message, **detail):
    raise RunError("invalid_input", message, detail or None)


def _list(names, most=LISTED) -> str:
    names = [str(n) for n in names]
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "") or "none"


def _bare(text) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def key(text) -> str:
    """A label as it is compared: case, punctuation, plurals, "cell" and the spelling of tumor left out. A sign after a
    marker is kept: CD4- is not CD4."""
    try:
        from scimappro.sc._harmonize.names import nameKey

        found = nameKey(re.sub(r"_+", " ", str(text)))
    except Exception:  # noqa: BLE001 -- a SCIMAP Pro without it
        found = ""
    return found or _bare(text)


def close(name, names, most=3) -> list:
    """The names written most like `name`."""
    bare = {_bare(n): str(n) for n in names}
    return [bare[b] for b in difflib.get_close_matches(_bare(name), list(bare), n=most, cutoff=0.6)]


def one_of(name, names) -> str | None:
    """The one of `names` that `name` is, however it is written; None when none is, or several could be."""
    names, text = [str(n) for n in names], str(name).strip()
    if text in names:
        return text
    for read in (str.casefold, _bare, key):
        want = read(text)
        found = [n for n in names if want and read(n) == want]
        if len(found) == 1:
            return found[0]
        if found:
            return None
    return None


#: "all but P06", "not P06", "everyone except P06".
_BUT = re.compile(r"\s*(?:(?:all|every(?:one|thing)?|any(?:one|thing)?)\s+(?:but|except(?:\s+for)?|other\s+than)|not|without|except)\s+(\S.*?)\s*", re.I)


def _argument(name, there) -> str | None:
    """The one argument of a function that `name` is short for: `by` for `groupBy`, `replicate` for `replicateBy`."""
    want = re.sub(r"[^a-z0-9]", "", str(name).lower())
    if want in ("by", "groupby", "group", "groups") and "groupBy" in there:
        return "groupBy"
    fits = [f for f in there if f.lower().startswith(want) or f.lower().endswith(want)] if len(want) > 3 or want == "by" else []
    return fits[0] if len(fits) == 1 else None


# -- markers -------------------------------------------------------------------------------------------------------


def _graph():
    from plexora.plugins.scimap.server.adapter import scimappro

    return scimappro().hl.markerGraph


@functools.lru_cache(maxsize=512)
def _node(name) -> dict:
    try:
        row = (_graph().lookup([name])["markers"] or [{}])[0]
    except Exception:  # noqa: BLE001 -- the names are still compared as written
        return {}
    return (row.get("node") or {}) if row.get("found") else {}


def marker(name, markers) -> str | None:
    """The marker of the panel that `name` is: as written, else as the marker graph knows both."""
    markers = [str(m) for m in markers]
    found = one_of(name, markers)
    if found or len(markers) > 2000:    # a transcript panel: genes go by their own names
        return found
    asked = _node(str(name).strip())
    if not asked.get("id"):
        return None
    same = [m for m in markers if _node(m).get("id") == asked["id"]]
    return same[0] if len(same) == 1 else None


#: The whole panel, as people and models say it.
_EVERY = frozenset({"all", "*", "every", "everything", "all markers", "all genes", "all features", "every marker", "every gene"})


def markers_of(names, markers, what="marker") -> list:
    """Every one of `names` as the panel has it; refused with the closest names when one is not there."""
    if len(names) == 1 and str(names[0]).strip().casefold() in _EVERY and one_of(names[0], markers) is None:
        return [str(m) for m in markers]
    out = []
    for name in names:
        found = marker(name, markers)
        if found is None:
            near = close(name, markers)
            _refuse(f"There is no {what} {str(name)!r} in this data." + (f" Is it {' or '.join(near)}?" if near else "")
                    + f" The markers: {_list(markers)}.")
        out.append(found)
    return list(dict.fromkeys(out))


# -- cell types ----------------------------------------------------------------------------------------------------


@functools.lru_cache(maxsize=1)
def _tree():
    """SCIMAP Pro's lineage tree and its words for a cell's state; None with one that has none."""
    try:
        from scimappro._ontology import seed
        from scimappro.sc._harmonize import names

        return names.build(seed.entries(None, "lineage")), names.stateWords([], []), names
    except Exception:  # noqa: BLE001 -- the graph's own names are still read
        return None


@functools.lru_cache(maxsize=512)
def cell_type(name) -> dict:
    """What a cell type's name says, however it is put ("CTL", "malignant cells", "exhausted T cells"): `{name, kinds,
    states, tumor}`. `kinds`: Cell Ontology ids and names, itself first and then what it is a kind of. Empty when it
    is not the name of a cell type."""
    held = _tree()
    if held is None:
        return {}
    tree, states, names = held
    n = len(tree)
    try:
        info = names.canonicalise(str(name), tree, states=states)
    except Exception:  # noqa: BLE001
        return {}
    if info.kind != "node" or info.node <= 0:
        return {}
    chain = tree.chain(info.node)
    tumor = tree.generic in chain
    lineages = [i for i in range(1, n) if tumor and i in tree.tumourLineages]
    return {"name": tree.names[info.node], "states": [str(s) for s in info.states], "tumor": tumor, "how": info.how,
            "kinds": [(tree.clId[i], tree.names[i]) for i in [*chain, *lineages] if i != tree.generic]}


_SIGNED = re.compile(r"[A-Za-z0-9][+\-\u2212](?=\s|$)|\b(?:positive|negative|pos|neg|high|low|hi|lo|bright|dim|expressing)\b", re.I)


def broader(name, values) -> list:
    """The cell types of `values` that `name` covers, where it is none of them itself: "T cell" of data that says CD8 T
    cell, CD4 T cell and Treg, "lymphocytes" of T, B and plasma cells. Empty unless it covers two (2026-12-30: "T cells"
    was answered with the CD8 T cells alone)."""
    if one_of(name, values) or _SIGNED.search(str(name)):    # "PD-1+ T cell" is some of them, whatever the panel holds
        return []
    try:
        from scimappro._ontology.ontology import isUnder
    except Exception:  # noqa: BLE001 -- a SCIMAP Pro without it
        return []
    said = cell_type(re.sub(r"(?i)\blymphoid(?:\s+cells?)?\b", "lymphocyte", str(name)))    # the Cell Ontology's word for them
    if not said or said["states"] or said["tumor"] or not said["kinds"]:
        return []
    (term, called), out = said["kinds"][0], []
    for value in values:
        held = cell_type(re.sub(r"^\s*\d+\s*[:.]\s*", "", str(value)))
        kinds = held.get("kinds") or []
        if kinds and not held["tumor"] and (any(k[1] == called for k in kinds) or term and kinds[0][0] and isUnder(kinds[0][0], term)):
            out.append(str(value))
    return out if len(out) > 1 else []


# -- settings ------------------------------------------------------------------------------------------------------


class Reader:
    """The names of one notebook's data, and a tool's settings read against them. `read`: what was read as what."""

    def __init__(self, notebook_id, data_id=None):
        from plexora.plugins.scimap.server import notebooks, store, tools

        self.document = store.load(notebook_id)
        self.work = notebooks.work_of(self.document, data_id or self.document.get("data_current") or notebooks.MAIN)
        self.markers = [str(m) for m in self.work.get("markers") or ()]
        self.columns = {str(c["name"]): c for c in self.work.get("columns") or ()}
        self.roles = tools.column_roles(self.document, self.work)
        self.samples = tools._sample_rows(self.document)  # noqa: SLF001
        self.read = {}

    def _said(self, asked, found):
        if str(asked) != str(found):
            self.read[str(asked)] = str(found)
        return found

    # -- one name

    held: dict = {}

    def sample_columns(self) -> list:
        return list(dict.fromkeys(c for row in self.samples.values() for c in row or {}))

    def column(self, name) -> str | None:
        found = one_of(name, [*self.columns, *[c for c in self.sample_columns() if c not in self.columns]])
        return self._said(name, found) if found else None

    def lacks(self, name) -> bool:
        """No column of this data or its samples, and no value of one, is called this."""
        known = [*self.columns, *self.sample_columns()]
        return one_of(name, known) is None and self.saying([name]) is None

    def lacks_group(self, name) -> bool:
        """`name` is a column, and no column holds a value called so."""
        return self.column(name) is not None and self.saying([name]) is None

    def values(self, column) -> list:
        """What a column holds; empty for one of numbers."""
        held = [str(v) for v in (self.columns.get(column) or {}).get("categories") or ()]
        return held or sorted({str((row or {}).get(column)) for row in self.samples.values() if (row or {}).get(column)})

    def value(self, name, column) -> str:
        """One of a column's values; refused with those it has."""
        there = self.values(column)
        found = one_of(name, there)
        if found is None:
            near = close(name, there)
            _refuse(f"{column} has no {str(name)!r}." + (f" Is it {' or '.join(near)}?" if near else "")
                    + f" It has {_list(there)}.")
        return self._said(name, found)

    def saying(self, names) -> str | None:
        """The column whose values the names are: cell types before clusters, and one this notebook reads anyway first."""
        order = [c for role in _SAYS_WHAT for c, r in self.roles.items() if r == role]
        latest = self._latest_labels()
        if latest:
            order = [latest, *[c for c in order if c != latest]]
        # Written exactly so somewhere, before anything alike: "CD163+ Macrophage" was read as the rule
        # "CD163+ → Macrophage." of the column that says why each cell has its type.
        return next((c for c in order if all(str(n) in self.values(c) for n in names)), None) \
            or next((c for c in order if all(one_of(n, self.values(c)) for n in names)), None) \
            or next((c for c in order if self.roles[c] == "labels" and all(self.each(n, c) for n in names)), None)

    def each(self, name, column) -> list:
        """The values of a column that a name says: the one it is, or every cell type it covers. Empty when none is."""
        there = self.values(column)
        found = one_of(name, there)
        return [found] if found else [] if marker(name, self.markers) else broader(name, there)

    # -- a tool's settings

    def settings(self, tool, params, held=None) -> dict:
        """`params` with every marker, column and value as this data names it. What names nothing here is refused.
        `held`: the settings the step has already, which these change."""
        from plexora.plugins.scimap.server import functionstep, tools

        out = dict(params or {})
        fields = {f["name"]: f for f in (tools.TOOLS.get(tool) or {}).get("fields") or ()}
        if tool == functionstep.TOOL and isinstance(out.get("arguments"), dict):
            # The function's own settings are read as any step's are: other capitals, a column or marker said otherwise.
            fields = {f["name"]: f for f in functionstep.fields(str(out.get("function") or ""))}
            called = {n.casefold(): n for n in fields}
            taken = {called.get(str(k).casefold().replace("_", ""), k): v for k, v in out["arguments"].items()}
            for name in [k for k in taken if k not in fields]:
                own = _argument(name, [f for f in fields if f not in taken])
                if own:
                    taken[own] = taken.pop(name)
            out["arguments"] = self._named(taken, fields, held=(held or {}).get("arguments"))
            self._groups_said(out["arguments"], fields)
            return out
        return self._named(out, fields, held, tool)

    def _named(self, out, fields, held=None, tool=None) -> dict:
        self.held = dict(held or {})
        given = [n for n in out if n in fields and out[n] not in (None, "", [], {})]
        for name in given:
            kind = fields[name]["kind"]
            if kind in _MARKER_KINDS or fields[name].get("of") == "@markers":
                many = isinstance(out[name], (list, tuple))
                if self.markers and (many or isinstance(out[name], str)):
                    asked = list(out[name]) if many else [out[name]]
                    there = {a: marker(a, self.markers) for a in asked}
                    if any(there.values()):
                        # Some of a list the panel does not have: the rest is measured, and those are said.
                        self.read.update({str(a): "not in this data, left out" for a, m in there.items() if m is None})
                        asked = [a for a in asked if there[a]]
                    found = markers_of(asked, self.markers) if len(asked) == 1 and not there[asked[0]] \
                        else [self._said(a, there[a]) if there[a] else markers_of([a], self.markers)[0] for a in asked]
                    many = many or len(found) > 1
                    found = list(dict.fromkeys(found))
                    out[name] = found if many or kind != "category" else found[0]
        for name in given:
            if fields[name]["kind"] in ("column", "columns") and fields[name].get("role") not in ("result", "nuclear"):
                self._named_column(out, fields, name)
        for name in given:
            f = fields[name]
            if f["kind"] in ("categories", "category") and f.get("of") and not str(f["of"]).startswith("@"):
                self._named_values(out, fields, name)
        if tool == "name_groups" and isinstance(out.get("names"), dict) and out.get("source") in self.columns:
            out["names"] = {self.value(k, out["source"]): v for k, v in out["names"].items()}
        return out

    def _named_column(self, out, fields, name):
        from plexora.plugins.scimap.server import tools

        f = fields[name]
        asked = out[name] if isinstance(out[name], (list, tuple)) else [out[name]]
        found = []
        for one in asked:
            column = self.column(one) or self._column_of_step(one) or self._cell_types(one)
            if column is None:
                # "source: Tumor": the value was given where its column goes.
                holds = next((n for n, g in fields.items() if g.get("of") == name and g["kind"] in ("categories", "category")), None)
                chosen = out.get(holds) if holds else None
                named = [one] if not chosen else list(chosen) if isinstance(chosen, (list, tuple)) else [chosen]
                column = self.saying(named) if holds else None
                if column is None:
                    fit = tools.columns_for(f.get("role"), self.roles, self.work) if f.get("role") else []
                    if f.get("role") == "labels":    # the cell types before what the quality step and the rules wrote
                        fit = sorted(fit, key=lambda c: (self.roles.get(c) != "labels", c.startswith("quality_"), bool(re.search(r"_(?:competing|lineage|outcome|rationale|reason|state)$", c))))
                    near = close(one, fit or self.columns)
                    _refuse(f"The data has no column {str(one)!r} for {name}." + (f" Is it {' or '.join(near)}?" if near else "")
                            + (f" It takes one of: {_list(fit, 20)}." if fit else ""))
                if not chosen:
                    out[holds] = [one] if fields[holds]["kind"] == "categories" else one
                self.read[str(one)] = f"{holds} of {column}"
            found.append(column)
        out[name] = found if isinstance(out[name], (list, tuple)) else found[0]

    def _column_of_step(self, name) -> str | None:
        """A step given where its column goes: the column it wrote, else the one it read."""
        from plexora.plugins.scimap.server import notebooks

        cell = next((c for c in self.document.get("cells") or [] if c["id"] == name), None)
        eff = (notebooks._shown_run(cell) or {}).get("effective") or {} if cell else {}  # noqa: SLF001
        found = next((c for c in (eff.get("label"), (eff.get("inputs") or {}).get("source")) if c in self.columns), None)
        return self._said(name, found) if found else None

    def _cell_types(self, name) -> str | None:
        """SCIMAP Pro's own word for the cell types ("phenotype"), whatever this data calls them."""
        if str(name).casefold().replace("_", " ").rstrip("s") not in ("phenotype", "cell type", "celltype"):
            return None
        found = self._latest_labels()
        return self._said(name, found) if found else None

    def _latest_labels(self) -> str | None:
        from plexora.plugins.scimap.server import tools

        labels = tools.columns_for("labels", self.roles, self.work)
        return tools.default_choice("labels", labels, self.roles, self.document)

    def _groups_said(self, out, fields) -> None:
        """A function's groups (`reference`, `target`): written as its own columns hold them, where one does."""
        columns = [v for n, f in fields.items() if f["kind"] in ("column", "columns") and n in out
                   for v in (out[n] if isinstance(out[n], (list, tuple)) else [out[n]])]
        there = [v for c in columns for v in self.values(c)]
        for name, f in fields.items():
            if f["kind"] not in ("text", "literal") or f.get("result_of") or not isinstance(out.get(name), (str, list)):
                continue
            many = isinstance(out[name], list)
            asked = [v for v in (out[name] if many else [out[name]]) if isinstance(v, str)]
            found = [self._said(v, one_of(v, there) or v) for v in asked]
            if asked and (not many or len(found) == len(out[name])):
                out[name] = found if many else found[0]

    def _named_values(self, out, fields, name):
        f = fields[name]
        many = isinstance(out[name], (list, tuple))
        asked = [str(v) for v in (out[name] if many else [out[name]])]
        column = out.get(f["of"]) or self.held.get(f["of"])
        if isinstance(column, (list, tuple)):
            return
        if not column and fields.get(f["of"], {}).get("role") not in ("labels", "labels_states", "areas"):
            return    # groups of samples: the tool asks which column holds them
        if not column:
            column = self.saying(asked)
            if column is None:
                held = [c for c, r in self.roles.items() if r in _SAYS_WHAT[:2]]
                if not held:
                    return    # nothing says what the cells are yet: the tool says what to run first
                _refuse(f"No column has {_list(asked)} among its values. "
                        + " ".join(f"{c}: {_list(self.values(c), 20)}." for c in held[:3]))
            out[f["of"]] = column
        if column not in self.columns and column not in self.sample_columns() or not self.values(column):
            return
        found = list(dict.fromkeys(self.value(v, column) for v in asked))
        out[name] = found if many or f["kind"] == "categories" else found[0]

    def only(self, only) -> dict:
        """`only` with its columns and values as the data has them. `{"cell type": ["macrophages"]}` is `celltypes`."""
        if not isinstance(only, dict):
            return only
        out = {}
        for column, rule in only.items():
            rule = self._but(column, rule)
            values = rule if isinstance(rule, (list, tuple)) else [rule] if isinstance(rule, str) else None
            found = self.column(column)
            if found is None and values:
                found = self.saying(values)
                if found:
                    self.read[str(column)] = found
            if found is None:
                out[str(column)] = rule    # agentsteps._where refuses it, with the columns there are
                continue
            if not values or not self.values(found):
                out[found] = rule
                continue
            out[found] = []
            for v in values:
                each = self.each(v, found) if len(self.values(found)) < 500 else []
                if len(each) > 1:
                    self.read[str(v)] = ", ".join(each)
                out[found] += [e for e in (each if len(each) > 1 else [self.value(v, found)]) if e not in out[found]]
        return out

    def _but(self, column, rule):
        """"All but P06", said as {"not": ["P06"]} or in words: the values that are left."""
        found, less = self.column(column), None
        if isinstance(rule, dict) and set(rule) <= {"not", "except", "exclude", "all_but"} and rule:
            less = next(iter(rule.values()))
            less = [less] if isinstance(less, str) else less
        elif isinstance(rule, str) or isinstance(rule, (list, tuple)) and rule and all(isinstance(v, str) for v in rule):
            said = [rule] if isinstance(rule, str) else rule
            there = self.values(found) if found else []
            cut = [_BUT.fullmatch(v) for v in said]
            less = [m[1] for m in cut] if all(cut) and not any(one_of(v, there) for v in said) else None
        if not found or not less or not self.values(found):
            return rule
        gone = {e for v in less for e in (self.each(v, found) or [self.value(v, found)])}
        left = [v for v in self.values(found) if v not in gone]
        if not left:
            _refuse(f"Nothing of {column} is left without {', '.join(map(str, less))}.")
        self.read[f"all but {', '.join(map(str, less))}"] = f"{len(left)} of {len(left) + len(gone)} in {found}"
        return left

    def between(self, between) -> dict:
        """The comparison's columns and groups as the sample sheet has them."""
        out = dict(between or {})
        for name in ("by", "replicate", "strata", "pair", "patient"):
            if isinstance(out.get(name), str) and self.column(out[name]):
                out[name] = self.column(out[name])
        for name in ("adjust", "covariate"):
            if out.get(name):
                out[name] = [self.column(c) or c for c in ([out[name]] if isinstance(out[name], str) else out[name])]
        by = out.get("by")
        if isinstance(by, str) and self.values(by):
            if out.get("groups"):
                out["groups"] = [self.value(v, by) for v in ([out["groups"]] if isinstance(out["groups"], str) else out["groups"])]
            if out.get("reference"):
                out["reference"] = self.value(out["reference"], by)
        return out

    def view(self, opts) -> dict:
        """A plot's settings: the markers and images they name."""
        out, images = dict(opts or {}), [str(i) for i in self.work.get("images") or ()]
        for name, value in out.items():
            many = isinstance(value, (list, tuple))
            asked = value if many else [value]
            if not value or not all(isinstance(v, str) for v in asked):
                continue
            if name in ("markers", "markerA", "markerB"):
                found = [self._said(v, markers_of([v], self.markers)[0]) for v in asked] if self.markers else asked
            elif name in ("image", "images"):
                found = [self._said(v, one_of(v, images) or v) for v in asked]
            else:
                continue
            out[name] = list(found) if many else found[0]
        return out

    def row(self, names) -> list:
        """What a hypothesis is about, as the data names it: cell types or markers. One it does not have stays."""
        out = []
        for name in names or ():
            column = self.saying([name])
            found = (one_of(name, self.values(column)) if column else None) or marker(name, self.markers) or name
            out.append(self._said(name, found))
        return out
