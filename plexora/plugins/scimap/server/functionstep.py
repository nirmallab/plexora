"""Any SCIMAP Pro function as a notebook step.

The notebook has a card for the analyses people reach for. SCIMAP Pro has
more (gene programs, marker scores, colocalization at several radii, niche
comparisons, a cohort summary...), and a step made of one of those is as
much a step as the rest: a form, a run with versions and lineage, a result
table, plots, a line in the exported script. The form is written by SCIMAP
Pro's own registry record, so a function a new release adds is a step the
day it is installed.

Settings: `{"function": "sc.nmfPrograms", "arguments": {"nPrograms": 8}, "label": None}`.

A function a card already runs is refused here with the card's name: one
analysis has one implementation. So are the plots (a step's own views draw
them) and the calls that change or replace the data itself (Subset, Prepare
and Label cells do that, and can be undone).
"""

from __future__ import annotations

import ast
import functools
import json
import re

from plexora.plugins.scimap.server import lexicon, registry

TOOL = "function"

#: Calls that rewrite the data other steps read, or join in data of another kind; never one step's result.
CHANGES_DATA = {
    "pp.dropFeatures": "Choose the markers in Prepare data instead.",
    "pp.coordinatesFromObsm": "Set the coordinates in Data settings instead.",
    "pp.micronCoordinates": "Set the pixel size in Data settings instead.",
    "pp.flagInvalid": "Prepare data already flags the cells it could not read.",
    "tl.addMetadata": "Add sample columns in Prepare data instead.",
    "tl.subsetTree": "Use a Subset step instead.",
    "tl.rename": "Use Name groups instead.",
    "tl.labelCells": "Draw or select the cells on a plot instead.",
}

#: Arguments the notebook fills by itself, never on the form.
_OWN = frozenset({"label", "xCoordinate", "yCoordinate", "zCoordinate", "imageId", "sectionId", "recompute", "verbose",
                  "outputDir", "streamData", "maxWorkers", "progress", "sdataTable", "show", "fileName", "useGPU",
                  "returnData", "chunkSize", "maxMemory", "backend", "device"})

#: Which of the notebook's column roles an argument reads, by its name. SCIMAP Pro names them the same way
#: throughout; one that is not here is offered every grouping column.
_ROLES = {
    "phenotype": "labels", "cellType": "labels", "labels": "labels", "annotationA": "labels",
    "annotationB": "labels", "subCluster": "labels", "feature": "labels", "compareTo": "labels",
    "niche": "areas", "region": "areas", "domains": "areas", "roi": "areas", "roiColumn": "areas",
    "replicateBy": "replicates", "pairBy": "samples", "condition": "samples", "variable": "samples",
    "batch": "batches", "sampleBy": "replicates", "scoreBy": "replicates",
}
_ACRONYMS = {"nmf": "NMF", "paga": "PAGA", "qc": "QC", "gmm": "GMM", "pca": "PCA", "umap": "UMAP", "rois": "ROIs",
             "roi": "ROI", "de": "DE"}
_MARKERS = frozenset({"features", "subsetMarkers", "markers", "genes", "subsetFeatures"})
_COUNTS = re.compile(r"raw counts, not|at the counts|should be raw counts", re.I)
_TEXT_LIMIT = 220
#: Rows of a result table the page is sent.
ROWS = 500


def words(name) -> str:
    """`spatialColocalization` as "Spatial colocalization"."""
    parts = [p.lower() for p in re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", str(name))]
    parts = [_ACRONYMS.get(p, p) for p in parts]
    out = " ".join(parts)
    return out[:1].upper() + out[1:]


#: Names that camelCase alone reads badly.
_NAMES = {"cellCellCommunication": "Cell–cell communication", "communicationDifferential": "Communication between groups",
          "nicheDifferential": "Neighborhoods between groups", "geneSetEnrichment": "Gene set enrichment"}
_OPTIONS = {"knn": "Nearest cells", "ttest": "t-test", "gsea": "GSEA", "dpt": "Diffusion pseudotime", "mad": "MAD",
            "mannwhitney": "Mann–Whitney", "kruskal": "Kruskal–Wallis", "chi2": "Chi-squared", "pc1": "First component",
            "pydeseq2": "PyDESeq2"}


def title(key) -> str:
    """A function's name as a step's title."""
    if key in _IN_WORDS:
        return _IN_WORDS[key][0]
    name = str(key or "").split(".", 1)[-1]
    return _NAMES.get(name) or (words(name) if name else "SCIMAP Pro function")


def _option(value) -> str:
    return _OPTIONS.get(value) or (words(value) if value.islower() else value)


def _sentence(text) -> str:
    """The first sentence, in words, with the code marks gone."""
    said = re.sub(r"\s+", " ", re.sub(r"`{1,2}([^`]*)`{1,2}", r"\1", str(text or ""))).strip()
    match = re.match(r"(.+?[.!?])(\s|$)", said)
    said = match.group(1) if match else said
    return said if len(said) <= _TEXT_LIMIT else said[:_TEXT_LIMIT - 1].rstrip() + "…"


# -- which functions ------------------------------------------------------------------


@functools.lru_cache(maxsize=1)
def _cards() -> dict:
    """`{function: tool}` for the calls a card makes, by the graph's own account of every function."""
    from plexora.plugins.scimap.server import graph, tools

    out = {spec["call"]: tool_id for tool_id, spec in tools.TOOLS.items() if spec.get("call") and tool_id != TOOL}
    for key, (kind, where) in graph.classification().items():
        if kind == "step":
            out.setdefault(key, where)
    # A retired card's analysis lives in the card that took it over.
    moved = {"region_enrichment": "composition", "region_expression": "expression"}
    return {key: moved.get(tool, tool) for key, tool in out.items() if tool in tools.TOOLS}


def named(key) -> str:
    """The function meant by `key`: its own name, or the one function of that name however it was written
    (`cohort.sample_size` for `tl.sampleSize`)."""
    from plexora.plugins.scimap.server import catalog

    known = catalog.offered()
    if key in known:
        return key

    def plain(name):
        return re.sub(r"[^a-z0-9]", "", str(name).split(".")[-1].lower())

    meant = [k for k in known if plain(k) == plain(key)]
    same = [k for k in meant if k.split(".")[0] == str(key).split(".")[0]] or [k for k in meant if not k.startswith("pl.")]
    return same[0] if len(same) == 1 else key


def its_card(key) -> str | None:
    """The analysis of its own that runs this function, where a step made of the function is refused for it."""
    from plexora.plugins.scimap.server import catalog

    return _cards().get(key) if key in catalog.offered() and key not in BESIDE_CARD and key not in CHANGES_DATA else None


def refusal(key) -> str | None:
    """Why `key` cannot be a function step, or None when it can."""
    from plexora.plugins.scimap.server import catalog, tools

    from plexora.plugins.scimap.server import agentsteps

    known = catalog.offered()
    if key not in known and key in tools.TOOLS:
        return f"{key} is a tool of its own, not a function: call it as `tool` {key!r}, with its settings in `params`."
    if key not in known:
        return f"SCIMAP Pro has no function {key!r}. scimap_find_tool finds one by what you want to learn."
    if key.startswith("pl."):
        return "A plot is a view of a step's result: open it from the step that made the numbers."
    if key in CHANGES_DATA:
        return CHANGES_DATA[key]
    card = _cards().get(key)
    if card and key not in BESIDE_CARD:
        return (f"{tools.TOOLS[card]['name']} runs this: use tool {card!r}, not a function."
                + (f" {agentsteps.SUBSET_TAKES}" if card == "subset" else ""))
    if known[key].get("derives"):
        return "This makes a new data file. Use a Subset step to work on part of the cells."
    return None


@functools.lru_cache(maxsize=1)
def offered() -> dict:
    """`{key: record}` of the functions a step can be made of."""
    from plexora.plugins.scimap.server import catalog

    return {key: rec for key, rec in catalog.offered().items() if refusal(key) is None}


#: Functions a tool runs for one thing they do, and that answer another question by themselves: `(name, what for)`.
BESIDE_CARD = {
    "sp.spatialQcMetrics": ("Tissue edge", "Marks the cells within a chosen distance (edgeDistance) of the outer edge of the "
                            "tissue, its rim or border: to compare edge with interior, or to leave the outer part out with a subset."),
}
#: The functions named and described here for what they answer, where SCIMAP Pro's own name says how.
_IN_WORDS = {**BESIDE_CARD, "tl.cohortDesign": (
    "Compare patient details", "Whether two groups of patients or samples are alike or differ in their other details (age, sex, "
                               "site, batch), each tested: a study's first table, and what could confound a comparison.")}


def listing(work=None) -> list:
    """The functions for the picker: `{key, name, summary, group, evidence}`, those that read this kind of data
    first asked for by the registry's `modalities`."""
    mode = str((work or {}).get("mode") or "")
    kind = "spatialTranscriptomics" if mode.startswith("st") else "imaging" if work else None
    out = []
    for key, rec in offered().items():
        fits = rec.get("modalities") or []
        if kind and fits and kind not in fits:
            continue
        out.append({"key": key, "name": title(key), "summary": _IN_WORDS[key][1] if key in _IN_WORDS else _sentence(rec.get("summary")),
                    "group": rec.get("section") or rec.get("group") or "",
                    "tests": rec.get("evidence") == "cohort",
                    "find": " ".join([key, *(rec.get("synonyms") or []), *(rec.get("use_when") or [])]).lower()[:600]})
    return sorted(out, key=lambda r: (r["group"], r["name"]))


# -- its form ----------------------------------------------------------------------------


def _literal(text):
    if text is None:
        return None
    try:
        return ast.literal_eval(str(text))
    except (ValueError, SyntaxError):
        return None


def _kind(param, record) -> tuple:
    """`(field kind, extra)` for one argument, from its type, name and words."""
    name, takes = param["name"], str(param.get("type") or "")
    said = str(param.get("description") or "")
    methods = [m["name"] for m in record.get("methods") or []]
    default = _literal(param.get("default"))
    if methods and name in ("method", "mode", "what", "kind") and (default in methods or default is None):
        return "select", {"choices": [[m["name"], _option(m["name"])] for m in record["methods"]],
                          "help_by": {m["name"]: _sentence(m.get("body")) for m in record["methods"]}}
    column = re.match(r"\s*(the |a |another |the (first|second) )?`+obs`+ column", said, re.I) or name in _ROLES
    if column and "list" in takes and name not in _ROLES:
        return "columns", {"role": "any"}
    if column and "str" in takes and "`obs` columns" not in said[:20]:
        return "column", {"role": _ROLES.get(name, "any")}
    if name in _MARKERS and "dict" not in takes and ("list" in takes or "str" in takes):
        return "markers", {}
    if name == "layer":
        return "layer", {}
    if takes == "bool":
        return "toggle", {}
    if takes in ("int", "float", "int | str", "str | int", "float | str", "str | float", "str | int | float"):
        if name in ("randomState", "seed"):
            return "seed", {}
        if takes in ("int", "float") or isinstance(default, (int, float)):
            return "number", {"step": 1 if takes.startswith("int") else "any"}
    if takes == "str" and isinstance(default, str):
        # The options its own description lists, the default among them: 'radius', 'knn' or 'delaunay'.
        names = {p["name"] for p in record.get("params") or []}
        listed = [v for v in dict.fromkeys(re.findall(r"['\"]([A-Za-z][A-Za-z0-9_+-]*)['\"]", said)) if v not in names]
        if default in listed and 2 <= len(listed) <= 6 and not re.match(r"\s*(key|name|the label|`+obs)", said, re.I):
            return "select", {"choices": [[v, _option(v)] for v in listed]}
    if takes.startswith(("dict", "list", "tuple")) or "tuple" in takes:
        return "literal", {}
    return "text", {}


def _result_of(param, record) -> list:
    """The functions whose stored result this argument names (`values="compareGroups"`), [] when it names none."""
    from plexora.plugins.scimap.server import catalog

    default = _literal(param.get("default"))
    if not isinstance(default, str) or not default:
        return []
    needs = [n for n in (record.get("requires") or {}).get("uns") or [] if n == default or n.startswith(f"{default}_")]
    made = catalog.load().get("producers") or {}
    # An embedding another function makes (`useRep="X_diffmap"`), and not one of the notebook's own steps.
    found = {key for n in needs for key in made.get(f"uns:{n}") or []} or \
        {key for key in made.get(f"obsm:{default}") or [] if key not in _MADE_BY}
    return sorted(found) if all(k in catalog.offered() for k in found) else []


def stored(field, document, cell_id=None) -> list:
    """The results a `result_of` setting can read, latest last: `[(step id, its name in the data)]`."""
    from plexora.plugins.scimap.server import notebooks

    out = []
    for cell in (document or {}).get("cells") or []:
        if cell["id"] == cell_id:
            break
        eff = (notebooks._shown_run(cell) or {}).get("effective") or {}  # noqa: SLF001
        if eff.get("key") in field["result_of"] and eff.get("label"):
            out.append((cell["id"], eff["label"]))
    return out


def _stored(field, value, document, cell_id, work) -> str:
    """The stored result a setting reads: the one named, by its step's id or its name; else the latest above."""
    from plexora.plugins.scimap.server import tools

    held = stored(field, document, cell_id)
    if value:
        named = dict(held).get(str(value), str(value))
        kept = {str(k) for slot in ("uns", "obsm") for k in work.get(slot) or []}
        if named in dict(held).values() or {named, f"{named}_params"} & kept:
            return named
    makes = " or ".join(title(k) for k in field["result_of"])
    if value and held:
        raise ValueError(f"{field['label']}: no result is called {value!r}. There is "
                         + ", ".join(f"{name} (step {cid})" for cid, name in held) + ".")
    if not held:
        said = f"{field['label']} is the result of {makes}: run that first."
        only = field["result_of"][0] if len(field["result_of"]) == 1 else None
        if only and refusal(only) is None and not _tests(only) and not any(f["required"] for f in fields(only)):
            # It needs nothing chosen: an assistant's step has it run first.
            raise tools.StepFirst(TOOL, said, {"function": only})
        raise ValueError(said)
    return held[-1][1]


#: The setting the notebook's own pixel size answers.
MICRONS = "micronsPerUnit"


#: How a typed setting is written, shown in its empty box.
_EXAMPLES = {"markers": '{"T cell": ["CD3D"]}', "geneSets": '{"T cell": ["CD3D"]}',
             "pairs": '[("CXCL12", "CXCR4")]', "pathways": '{"CXCL": [("CXCL12", "CXCR4")]}'}


@functools.lru_cache(maxsize=256)
def fields(key) -> tuple:
    """The form of one function, in the notebook's own field kinds, from its registry record."""
    from plexora.plugins.scimap.server import catalog

    record = catalog.offered().get(key)
    if record is None:
        return ()
    out = []
    for param in record.get("params") or []:
        name = param["name"]
        if name in _OWN or param.get("plumbing") or not name.isidentifier() or param.get("group") == "output":
            continue
        kind, extra = _kind(param, record)
        if kind == "markers" and any(_result_of(p, record) for p in record.get("params") or []):
            kind = "literal"    # the rows of another step's result, not markers of the data
        default = _literal(param.get("default"))
        field = {"name": name, "label": words(name), "kind": kind, "help": _sentence(param.get("description")),
                 "default": list(default) if isinstance(default, tuple) else default,
                 "required": bool(param.get("required")) and default is None, **extra}
        if kind in ("number", "literal") and _LENGTH.search(str(param.get("description") or "")):
            field["length"] = True
        made_by = _result_of(param, record) if kind == "text" else []
        if made_by:
            field.update(result_of=made_by, default=None,
                         placeholder=f"The latest {' or '.join(title(k) for k in made_by)}")
        if field["required"]:
            # The step waits for it, and says so before Run (scimapCells.js `needs`).
            typed = kind in ("text", "literal", "number")
            field.update(need=1, need_text=f"Set {field['label']} first",
                         placeholder=_EXAMPLES.get(name, "Required") if typed else "Choose one or more")
        if kind == "layer":
            field["default"] = None
        if param.get("group") in ("advanced", "performance") or kind in ("seed", "layer"):
            field["more"] = True
        out.append(field)
    return tuple(out)


def describe(key) -> dict:
    """One function whole: what it is for, its settings, what it writes and the unit its numbers carry."""
    from plexora.plugins.scimap.server import catalog

    record = catalog.offered().get(key)
    if record is None:
        return {}
    unit = record.get("experimental_unit") or {}
    return {"function": key, "name": title(key), "summary": _IN_WORDS[key][1] if key in _IN_WORDS else _sentence(record.get("summary")),
            "use_when": list(record.get("use_when") or [])[:3], "not_when": list(record.get("not_when") or [])[:3],
            "evidence": record.get("evidence"), "unit": unit.get("kind"),
            "settings": [{**{k: v for k, v in f.items() if k not in ("need", "need_text", "length")},
                          **({"unit": 'px, or written with its unit: "10 µm"'} if f.get("length") else {}), **({"required": False, "help": "Left out: the notebook's pixel size."}
                                  if f["name"] == MICRONS else {})} for f in fields(key)],
            "writes": [o["spec"] for o in record.get("outputs") or [] if not o["spec"].endswith("_params}")],
            "views": [v["view"] for v in _plots(record)], "next": list(record.get("next") or [])}


# -- the settings as a call -----------------------------------------------------------------


#: How SCIMAP Pro says that an argument is a length on the tissue.
_LENGTH = re.compile(r"in\s+the\s+units\s+of\s+the\s+coordinate\s+columns")


def _measured(field, value, per):
    """A length written with its unit ("100 µm", or a list of them) in the unit of the positions, `per` µm each."""
    from plexora.plugins.scimap.server import units

    if isinstance(value, (list, tuple)):
        return [_measured(field, v, per) for v in value]
    if isinstance(value, str) and "," in value:
        return [_measured(field, v.strip(" []()"), per) for v in value.split(",") if v.strip(" []()")]
    given = units.with_unit(value)
    if given is None:
        return value
    number, unit = given
    if unit == "um" and not per:
        raise ValueError(f"The pixel size is not known, so {field['label'].lower()} cannot be set in µm.")
    if unit == "px" and per == 1.0:
        raise ValueError(f"The positions are in µm: set {field['label'].lower()} in µm.")
    return units.kept(number, per) if unit == "um" else number


def _coerce(field, value, per=None):
    """A value typed or sent as text, as the type its argument takes. `per`: µm in a unit of the positions."""
    if value in (None, "", [], {}):
        return None
    if field.get("length"):
        value = _measured(field, value, per)
    kind = field["kind"]
    if kind == "toggle":
        return value if isinstance(value, bool) else str(value).strip().lower() in ("true", "1", "yes", "on")
    if kind in ("number", "seed"):
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{field['label']} is a number, not {value!r}.") from None
        return int(number) if number.is_integer() and field.get("step") != "any" else number
    if kind in ("markers", "columns"):
        return [value] if isinstance(value, str) else list(value)
    if kind == "select":
        allowed = [c[0] for c in field["choices"]]
        if value not in allowed:
            raise ValueError(f"{field['label']} is one of {', '.join(allowed)}, not {value!r}.")
        return value
    if kind in ("literal", "text") and isinstance(value, str):
        text = value.strip()
        if text[:1] in "[{(" or kind == "literal":
            for read in (json.loads, ast.literal_eval):
                try:
                    return read(text)
                except (ValueError, SyntaxError):
                    continue
            if text[:1] in "[{(":
                raise ValueError(f"{field['label']} could not be read: check its brackets and quotes.")
            if text.lower().endswith(".gmt"):
                return text  # a file of sets, by its path
            return [_number(p.strip()) for p in text.split(",") if p.strip()]
    return value


def _number(text):
    try:
        number = float(text)
    except ValueError:
        return text
    return int(number) if number.is_integer() and "." not in text else number


def choices(role, roles, work) -> list:
    """The columns a field offers: those of its role first, then every other grouping column."""
    from plexora.plugins.scimap.server import tools

    first = [] if role in (None, "any") else tools.columns_for(role, roles, work)
    return list(dict.fromkeys([*first, *roles]))


def column_defaults(key, document, work, roles, cell_id=None) -> dict:
    """The column each argument reads when none is chosen: the registry's default when the data has it, else the
    latest of its role, as every card picks its own."""
    from plexora.plugins.scimap.server import tools

    have = {c["name"] for c in work.get("columns") or []}
    out = {}
    for f in fields(key):
        if f["kind"] != "column":
            continue
        if f["default"] is None and not f["required"]:
            continue
        if f["default"] in have:
            out[f["name"]] = f["default"]
            continue
        role = "samples" if f["name"] == "groupBy" and _tests(key) else f.get("role")
        if role in (None, "any"):
            role = "labels"
        found = tools.default_choice(role, tools.columns_for(role, roles, work), roles, document, cell_id=cell_id)
        if found:
            out[f["name"]] = found
    return out


def _microns(document, work) -> float | None:
    """Micrometres per unit of the coordinates the call reads, when the notebook knows it."""
    from plexora.plugins.scimap.server import units

    found = units.scale(document, work)
    return 1.0 if found["convert"] else found["microns_per_unit"]


def form(cell, document, work, roles) -> dict:
    """What the page draws a function step's form from: its fields with the columns each one offers, what an
    empty one reads, and the name the result gets."""
    params = cell.get("params") or {}
    key = params.get("function")
    if not key:
        return {"key": None, "name": title(None), "fields": []}
    refused = refusal(key)
    if refused:
        return {"key": key, "name": title(key), "refused": refused, "fields": []}
    from plexora.plugins.scimap.server import catalog

    record = catalog.offered()[key]
    out = []
    known = _microns(document, work) if work.get("exists") else None
    for f in fields(key):
        if f["name"] == MICRONS and known:
            continue  # the pixel size is the notebook's: nothing to ask
        shown = dict(f)
        if f["name"] == MICRONS:
            shown.update(label="Pixel size", need_text="Set Pixel size first", help="µm per pixel; 1 when the coordinates are in µm. Data settings can hold it.")
        if f["kind"] in ("column", "columns"):
            shown["choices"] = choices("samples" if f["name"] == "groupBy" and _tests(key) else f.get("role"),
                                       roles, work)
        out.append(shown)
    takes = {p["name"] for p in record.get("params") or []}
    return {"key": key, "name": title(key), "summary": _sentence(record.get("summary")),
            "use_when": list(record.get("use_when") or [])[:2], "tests": _tests(key), "fields": out,
            "defaults": column_defaults(key, document, work, roles, cell["id"]) if work.get("exists") else {},
            "default_label": _label(key, {}, takes, work, document, cell["id"]) if work.get("exists") else None}


def _tests(key) -> bool:
    from plexora.plugins.scimap.server import catalog

    return (catalog.offered().get(key) or {}).get("evidence") == "cohort"


def plan(params, work, document, cell_id) -> dict:
    """The step's call: `{key, kwargs, label, inputs}`, with every setting it was left to fill said in it."""
    from plexora.plugins.scimap.server import alike, catalog, pieces, tools, units

    key = str((params or {}).get("function") or "")
    if not key:
        raise ValueError("Choose a function first.")
    refused = refusal(key)
    if refused:
        raise ValueError(refused)
    record = catalog.offered()[key]
    form = {f["name"]: f for f in fields(key)}
    given = dict((params or {}).get("arguments") or {})
    unknown = [n for n in given if n not in form]
    if unknown:
        raise ValueError(f"{title(key)} has no setting {', '.join(map(repr, unknown))}. "
                         f"It has: {', '.join(form) or 'none'}.")
    roles = tools.column_roles(document, work)
    per = _microns(document, work) if any(form[n].get("length") for n in given) else None
    kwargs = {n: v for n, v in ((n, _coerce(form[n], v, per)) for n, v in given.items()) if v is not None}
    for name, column in column_defaults(key, document, work, roles, cell_id).items():
        kwargs.setdefault(name, column)
    if key == alike.FUNCTION and "candidateColumns" not in kwargs:
        found = alike.details(document, work, {v for v in kwargs.values() if isinstance(v, str)})
        if found:
            kwargs["candidateColumns"] = found
    if MICRONS in form and MICRONS not in kwargs and _microns(document, work):
        kwargs[MICRONS] = _microns(document, work)
    for name, f in form.items():
        if f.get("result_of"):
            kwargs[name] = _stored(f, kwargs.get(name), document, cell_id, work)
    _made_first(record, form, kwargs, work)
    missing = [form[n]["label"] for n in form if form[n]["required"] and n not in kwargs]
    if missing:
        raise ValueError(f"Set {' and '.join(missing)} first.")
    have = {c["name"] for c in work.get("columns") or []}
    gone = [kwargs[n] for n, f in form.items() if f["kind"] == "column" and n in kwargs
            and isinstance(kwargs[n], str) and kwargs[n] not in have]
    if gone:
        raise ValueError(f"The data has no column {gone[0]!r}.")
    takes = {p["name"] for p in record.get("params") or []}
    before = []
    if "layer" in takes:
        layer = next(p for p in record["params"] if p["name"] == "layer")
        chosen = kwargs.pop("layer", None)
        if chosen is None and _COUNTS.search(str(layer.get("description") or "")):
            chosen = "raw" if "raw" in (work.get("layers") or ["raw"]) else None
            read = {"layer": chosen}
        elif chosen is None and "aggregate" in takes and tools._rna(work) \
                and kwargs.get("aggregate", "sum") == "sum":  # noqa: SLF001
            read = {"layer": tools.counts_layer(work)}    # a sum over cells is of counts, never of their logs
        else:
            read, before = tools.matrix_for(work, chosen, takes_log="log" in takes)
        kwargs = {**kwargs, **{k: v for k, v in read.items() if k in takes and (k == "layer" or k not in given)}}
        if "aggregate" in takes and "aggregate" not in given and not tools._rna(work):  # noqa: SLF001
            kwargs["aggregate"] = "mean"    # intensities have no library to sum
    if "imageId" in takes:
        # Neighbor graphs are kept inside a piece of tissue; anything counted per sample is counted per image.
        kwargs["imageId"] = pieces.spatial_key(work) if "xCoordinate" in takes else \
            (work.get("image_column") or "imageid")
    if "xCoordinate" in takes:
        xy = {"xCoordinate": work.get("x_column") or "X_centroid", "yCoordinate": work.get("y_column") or "Y_centroid"}
        scaled = tools._micron_call(document, work, TOOL, work.get("image_column") or "imageid", xy)  # noqa: SLF001
        if scaled:
            before.append(scaled)
            xy = {"xCoordinate": units.X_UM, "yCoordinate": units.Y_UM}
        kwargs.update(xy)
    label = _label(key, params, takes, work, document, cell_id)
    if label:
        kwargs["label"] = label
    source = next((kwargs[n] for n in ("phenotype", "cellType", "labels", "niche", "groupBy") if n in kwargs), None)
    out = {"key": key, "kwargs": kwargs, "label": label,
           "inputs": {**({"source": source} if source else {}),
                      **{n: kwargs[n] for n, f in form.items() if f["kind"] == "column" and n in kwargs}}}
    if before:
        out["before"] = before
    # The labels a value on the cells is shown by, when the function itself read none.
    group = source if source in roles else tools.default_choice(
        "labels", tools.columns_for("labels", roles, work), roles, document, cell_id=cell_id)
    if group:
        out["display"] = {"group": group}
    return out


#: What a function reads that is made by one routine step on counts: the function making it, and that step.
_MADE_BY = {"pp.pca": "pca", "pp.neighbors": "pca"}


def _made_first(record, form, kwargs, work) -> None:
    """Refuses, naming the step to run, what a function reads and the data does not hold yet (components, a graph)."""
    from plexora.plugins.scimap.server import catalog, tools

    if not tools._rna(work):  # noqa: SLF001
        return
    made = catalog.load().get("producers") or {}
    for slot in ("obsm", "obsp"):
        held = set(map(str, work.get(slot) or []))
        for source in ("requires", "optional_reads"):
            for name in (record.get(source) or {}).get(slot) or []:
                field = next((f for f in form.values() if f["default"] == name), None)
                wanted = kwargs.get(field["name"], name) if field else name
                step = next((_MADE_BY[k] for k in made.get(f"{slot}:{wanted}") or [] if k in _MADE_BY), None)
                if step and wanted not in held:
                    raise tools.StepFirst(step, "Run PCA & neighbors first: this function reads what it makes.")


def _label(key, params, takes, work, document, cell_id):
    from plexora.plugins.scimap.server import tools

    if "label" not in takes:
        return None
    typed = str((params or {}).get("label") or "").strip()
    if typed:
        return typed
    cell = next((c for c in (document or {}).get("cells") or [] if c["id"] == cell_id), None)
    ran = ((cell or {}).get("run") or {}).get("effective") or {}
    taken = {c["name"] for c in work.get("columns") or []} | {str(k) for k in work.get("uns") or []} \
        | tools.other_labels(document or {}, cell_id)
    if ran.get("key") == key and ran.get("label"):
        return ran["label"]
    return tools._unique(key.split(".", 1)[-1], taken)  # noqa: SLF001


# -- its result ------------------------------------------------------------------------------


def per_sample(eff, work) -> bool:
    """Whether what a function wrote holds values Compare groups can read: a table over the cells (gene programs,
    pathway scores), averaged in each sample, or one row per sample. A test's own table holds neither."""
    from plexora.plugins.scimap.server import catalog

    key, label = (eff or {}).get("key"), (eff or {}).get("label")
    if not label or _tests(key):
        return False
    wrote = {str(o["spec"]) for o in (catalog.offered().get(key) or {}).get("outputs") or []}
    held = {str(k) for slot in ("uns", "obsm") for k in (work or {}).get(slot) or []}
    return "result:{label}" in wrote and label in held or f"{label}_samples" in held


def _outputs(eff) -> list:
    """`[(slot, name)]` the call writes, main result first, from the registry's templates."""
    from plexora.plugins.scimap.server import catalog

    record = catalog.offered().get(eff.get("key")) or {}
    out = []
    for o in record.get("outputs") or []:
        slot, _, name = str(o["spec"]).lstrip("~").partition(":")
        name = name.replace("{label}", str(eff.get("label")))
        if "{" not in name and not name.endswith("_params"):
            out.append((slot, name))
    return sorted(out, key=lambda o: o[1] != eff.get("label"))


def _cell(value):
    import math
    import numbers

    if value is None:
        return None
    if isinstance(value, (bool, str)):
        return str(value)
    if isinstance(value, numbers.Number):
        number = float(value)
        if math.isnan(number) or math.isinf(number):
            return None
        return int(number) if number.is_integer() and abs(number) < 1e15 else float(f"{number:.4g}")
    return str(value)


#: The columns a table shows; and, of one with a column per gene, how many genes each row names.
WIDE, TOP_OF_ROW = 40, 20


def _as_table(frame, name) -> dict | None:
    """A stored table as the page's `{columns, rows}`; its named index is a column too."""
    import pandas as pd
    from pandas.api.types import is_bool_dtype, is_numeric_dtype

    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return None
    plain = isinstance(frame.index, pd.RangeIndex) or \
        list(map(str, frame.index)) == [str(i) for i in range(len(frame))]
    if not plain:
        frame = frame.rename_axis(frame.index.name if frame.index.name not in (None, "index", "_index") else "name")
        frame = frame.reset_index()
    numbers = [c for c in frame.columns if is_numeric_dtype(frame[c]) and not is_bool_dtype(frame[c])]
    if len(frame.columns) > WIDE and len(numbers) > WIDE:
        # A column per gene: what each row is highest in, never the first genes of the alphabet.
        top = [", ".join(f"{c} {_cell(v)}" for c, v in row.nlargest(TOP_OF_ROW).items() if v > 0)
               for _, row in frame[numbers].astype(float).iterrows()]
        frame = frame.drop(columns=numbers).assign(**{f"highest of {len(numbers):,} columns": top})
    rank = next((c for c in ("pval_adj", "p_adj", "pval", "p_val", "p") if c in frame.columns), None)
    if rank:
        frame = frame.sort_values(rank, kind="stable")
    kept = frame.head(ROWS)
    columns = [{"key": str(c), "label": words(c) if re.fullmatch(r"[A-Za-z0-9_]+", str(c)) and str(c)[:1].islower()
                else str(c), **({"num": True} if is_numeric_dtype(frame[c]) and not is_bool_dtype(frame[c]) else {})}
               for c in frame.columns[:WIDE]]
    return {"name": name, "columns": columns, "total": len(frame),
            "rows": [[_cell(v) for v in row] for row in kept.iloc[:, :WIDE].itertuples(index=False, name=None)]}


def _read_table(path, slot, name):
    """`uns[name]`, or a per-cell result as the share of each column's cells: what it found, not every cell."""
    from plexora.plugins.scimap.server import results

    if slot != "uns":
        return None
    try:
        value = results._uns_frame(path, name)  # noqa: SLF001
    except KeyError:
        return None
    if isinstance(value, dict):
        import pandas as pd

        flat = {k: v for k, v in value.items() if isinstance(v, (str, int, float, bool)) or v is None}
        if not flat:
            return None
        value = pd.DataFrame({"name": list(flat), "value": [_cell(v) for v in flat.values()]})
        return {**_as_table(value, name), "facts": True}
    return _as_table(value, name)


def _cells_table(path, name, group):
    """A table over the cells (gene programs, pathway scores): the mean of each of its columns in each group of cells."""
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import results

    with results._open(path) as f:  # noqa: SLF001
        slot = next((s for s in ("obsm", "uns") if s in f and name in f[s]), None)
        if slot is None:
            return None
        frame = results._read(f[slot], name)  # noqa: SLF001
    labels = np.asarray(results.obs_column(path, group)).astype(str)
    if not isinstance(frame, pd.DataFrame) or len(frame) != len(labels):
        return None
    numbers = frame.select_dtypes("number")
    if numbers.empty:
        return None
    made = numbers.groupby(labels).mean().rename_axis(group)
    made.insert(0, "cells", pd.Series(labels).value_counts().reindex(made.index).to_numpy())
    return {**(_as_table(made, f"{name}_by_group") or {}), "means": True}


def _column_table(path, name, work):
    """What a function wrote on the cells: a grouping's counts, or a number's spread by image."""
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import results

    values = pd.Series(results.obs_column(path, name))
    if values.dtype.kind in "fiu" and values.nunique(dropna=True) > 2:
        image = work.get("image_column") or "imageid"
        each = values.astype(float).groupby(pd.Series(results.obs_column(path, image)).astype(str).values)
        parts = int(each.nunique().max())
        if each.ngroups > 1 and parts in (2, 3) and values.dtype.kind == "f" and values.nunique() > each.ngroups:
            made = each.agg(["min", "max"])    # one number for each part of an image, such as near and far
            return _as_table(made.rename_axis("image"), name), {"mean": float(made.mean(axis=None)), "per_part": [float(made["min"].min()), float(made["max"].max())]}
        if each.ngroups > 1 and parts == 1:    # one number an image, written on all its cells
            made = each.first()
            table = pd.DataFrame({"image": made.index, "cells": each.size().to_numpy(), "value": [round(v, 2 if abs(v) >= 0.2 else 4) for v in made]})
            return _as_table(table, name), {"mean": float(made.mean()), "medians": made.to_dict(), "per_image": True}
    if values.dtype.kind in "fiu" and values.nunique(dropna=True) > 12:
        image = work.get("image_column") or "imageid"
        by = pd.Series(results.obs_column(path, image)).astype(str) if image else pd.Series(["all"] * len(values))
        made = values.astype(float).replace([np.inf, -np.inf], np.nan).groupby(by.values).describe()
        made = made[["count", "mean", "25%", "50%", "75%"]].rename(columns={"50%": "median"}).rename_axis("image")
        spread = float(np.nanmax(values.astype(float)) - np.nanmin(values.astype(float)))
        numbers = made.columns.drop("count")
        made[numbers] = made[numbers].round(2 if spread >= 0.2 else 4)  # two decimals on screen
        return _as_table(made, name), {"mean": float(np.nanmean(values.astype(float))), "medians": made["median"].to_dict()}
    counts = values.astype(object).where(values.notna(), "not set").astype(str).value_counts()
    made = pd.DataFrame({"value": counts.index, "cells": counts.values,
                         "percent": 100.0 * counts.values / max(1, int(counts.sum()))})
    return _as_table(made, name), {"groups": int(len(counts))}


#: More kinds of cells than this in one table are read by nobody.
_KINDS = 60


def _by_kind(path, name, group, work) -> tuple:
    """`(table, what it says)` of a number a function gave every cell, for each cell type over the images: each image counts
    once, so a large one does not stand for all. (2026-12-30: fourteen steps, a subset and the function again for each type.)"""
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import results

    image = work.get("image_column") or "imageid"
    values = pd.Series(np.asarray(results.obs_column(path, name)))
    if not group or group == image or values.dtype.kind not in "fiu" or values.nunique(dropna=True) <= 12:
        return None, ""
    kinds = pd.Series(results.obs_column(path, group)).astype(object)
    kinds = kinds.where(kinds.notna(), None)
    if not 2 <= kinds.nunique() <= _KINDS:
        return None, ""
    cells = pd.DataFrame({"kind": kinds.astype(str).where(kinds.notna(), None).to_numpy(), "value": values.astype(float).replace([np.inf, -np.inf], np.nan).to_numpy(),
                          "image": pd.Series(results.obs_column(path, image)).astype(str).to_numpy()}).dropna()
    each = cells.groupby(["kind", "image"])["value"].agg(["size", "median"])
    each = each[each["size"] >= 10]["median"].unstack("image")    # fewer cells give no median worth holding against another
    if len(each) < 2:
        return None, ""
    places = 2 if np.nanmax(each.to_numpy()) - np.nanmin(each.to_numpy()) >= 0.2 else 4
    made = pd.DataFrame({"cells": cells.groupby("kind").size().reindex(each.index), "images": each.notna().sum(axis=1),
                         "median": each.median(axis=1).round(places), "lowest image": each.min(axis=1).round(places),
                         "highest image": each.max(axis=1).round(places), "highest in": each.idxmax(axis=1)})
    made = made.sort_values("median", ascending=False).rename_axis("cell type")
    table = _as_table(made, "each cell type")
    top = ", ".join(f"{k} ({v:g})" for k, v in made["median"].head(3).items())
    return table, f" By {str(group).replace('_', ' ')}, highest in {top}, lowest in {made.index[-1]} ({made['median'].iloc[-1]:g}): the median of each image's median."


def summarize(eff, path, work) -> dict:
    """The step's result: its main table, the other tables it wrote, and one line saying what is there. Nothing
    is read into the numbers: a function without a card has no reading written for it, and says so."""
    from plexora.plugins.scimap.server import acrosstypes, alike, bynumber, units

    key = eff.get("key")
    tables, facts, lead_facts = [], {}, None
    for slot, name in _outputs(eff):
        try:
            if slot == "obs":
                table, facts = _column_table(path, name, work)
            elif slot == "result":
                table = _cells_table(path, name, (eff.get("display") or {}).get("group") or work.get("image_column") or "imageid")
            else:
                table = _read_table(path, slot, name)
        except (KeyError, ValueError, TypeError):
            continue
        if table:
            lead_facts = facts if lead_facts is None else lead_facts
            tables.append(table)
    # What the call noted of itself never stands before what it found.
    if tables and tables[0].get("facts"):
        lead_facts = facts or lead_facts
        tables.sort(key=lambda t: bool(t.get("facts")))
    body = {"function": key, "function_name": title(key), "tables": tables[1:6]}
    if tables:
        lead = tables[0]
        body["table"] = lead
        body["headline"] = _headline(lead, key, eff, lead_facts)
    else:
        body["headline"] = {"strong": f"{title(key)} ran", "rest": ". Its result is stored with the cells.", "plain": True}
    group = (eff.get("display") or {}).get("group")
    on_cells = next((name for slot, name in _outputs(eff) if slot == "obs"), None)
    if on_cells and group:
        try:
            each, said = _by_kind(path, on_cells, group, work)
        except (KeyError, ValueError, TypeError):    # what is on the cells stands without it
            each, said = None, ""
        if each:
            body["tables"] = [each, *body["tables"]][:6]
            body["headline"]["rest"] = (body["headline"].get("rest") or "").rstrip() + said
    if key == bynumber.FUNCTION and tables:
        bynumber.read(body, eff)
    if key == acrosstypes.FUNCTION and tables:
        acrosstypes.read(body, eff)
    tested = _tests(key)
    body["contract"] = {"function": key, "tested": tested, "p_read": tested, "describes": not tested}
    if not tested:
        # Made from another step's result, it is about that step's samples: the registry says what to make of it.
        reads = next((offered().get(key, {}).get("experimental_unit") or {} for f in fields(key) if f.get("result_of")), {})
        body["notes"] = [{"kind": "caveat", "text": reads.get("note") and reads["note"].split(". ", 1)[-1]
                          or "Describes these cells. It tests nothing between patients."}]
    if key == alike.FUNCTION and tables:
        alike.read(body, eff)
    used = [f for f in fields(key) if f.get("length") and (eff.get("kwargs") or {}).get(f["name"]) is not None]
    per = units.per_px(work) if used else None
    if per:
        body["notes"] = [*body.get("notes", ()), {"kind": "caveat", "text": f"Distances in this table are in pixels: 1 px is {per:g} µm."}]
    return body


def _headline(table, key, eff, facts=None) -> dict:
    keys = [c["key"] for c in table["columns"]]
    rank = next((k for k in ("pval_adj", "p_adj") if k in keys), None)
    total = f"{table['total']:,}"
    if rank:
        at = keys.index(rank)
        low = sum(1 for r in table["rows"] if isinstance(r[at], (int, float)) and r[at] < 0.05)
        more = "at least " if low == len(table["rows"]) < table["total"] else ""
        return {"strong": f"{more}{low:,} of {total} rows".capitalize() if more else f"{low:,} of {total} rows",
                "rest": " have an adjusted p-value under 0.05."}
    if key == "tl.sampleSize":
        return _sizes(table, keys, eff)
    if key == "sp.spatialQcMetrics" and {"edgeCells", "nCells"} <= set(keys):
        edge, of = (sum(int(r[keys.index(k)] or 0) for r in table["rows"]) for k in ("edgeCells", "nCells"))
        return {"strong": f"{100 * edge / max(1, of):.0f}% of cells", "rest": " are at the edge of the tissue; the rest are its interior."}
    if table.get("means") and len(table["rows"]) > 1:
        # Where each value is strongest, over the groups of cells.
        rows = [r for r in table["rows"] if isinstance(r[1], (int, float)) and r[1] >= 20] or table["rows"]
        top = [(keys[i], max(rows, key=lambda r, i=i: r[i] if isinstance(r[i], (int, float)) else float("-inf"))[0])
               for i in range(2, min(len(keys), 5))]
        return {"strong": f"{title(key)} by {str(keys[0]).replace('_', ' ')}",
                "rest": ": " + ", ".join(f"{n} is highest in {g}" for n, g in top) + "."}
    if keys[:3] == ["value", "cells", "percent"]:
        top = table["rows"][0]
        return {"strong": f"{total} group{'s' if table['total'] != 1 else ''}",
                "rest": f" in {eff.get('label')}. The largest is {top[0]}, {top[2]:.0f}% of cells."}
    medians = {k: v for k, v in ((facts or {}).get("medians") or {}).items() if v == v}
    if medians:
        low, high = min(medians, key=medians.get), max(medians, key=medians.get)
        if low == high:
            return {"strong": f"{title(key)}: median {medians[high]:g}", "rest": "."}
        return {"strong": f"{title(key)} is highest in {high}",
                "rest": f" (median {medians[high]:g}) and lowest in {low} ({medians[low]:g})."}
    return {"strong": f"{total} row{'s' if table['total'] != 1 else ''}", "rest": f" from {title(key)}.",
            "plain": True}  # a count of rows is no finding (workflow._headline_line)


def _sizes(table, keys, eff) -> dict:
    """Sample size: what the clearest difference needs, and the hardest to show."""
    rows = [r for r in (dict(zip(keys, row)) for row in table["rows"]) if r.get("nPerGroup")]
    if not rows:
        return {"strong": "No number of samples can be given", "rest": ": the groups overlap completely."}
    power = f"{100 * float((eff.get('kwargs') or {}).get('power') or .8):.0f}%"

    def need(r):
        top = f" to {r['nPerGroupHigh']:,.0f}" if r.get("nPerGroupHigh") else " or more"
        return f"{r['nPerGroup']:,.0f} samples per group (range {r['nPerGroupLow']:,.0f}{top})"

    rows.sort(key=lambda r: r["nPerGroup"])
    first, last = rows[0], rows[-1]
    return {"strong": f"{first['feature']} needs {need(first)}",
            "rest": f" to show the difference seen here {power} of the time."
                    + (f" {last['feature']} needs the most: {need(last)}." if last is not first else "")}


def chips(eff, work) -> list:
    """The settings line: what was set to something other than its default, by its label."""
    out = []
    for f in fields(eff.get("key") or ""):
        value = (eff.get("kwargs") or {}).get(f["name"])
        if value in (None, "", [], {}) or f["kind"] == "layer":
            continue
        default = f["default"]
        same = list(value) == list(default) if isinstance(value, (list, tuple)) and isinstance(default, list) \
            else value == default
        if same and f["kind"] != "column":
            continue
        said = f"{len(value)} {f['label'].lower()}" if isinstance(value, (list, tuple)) and len(value) > 3 else \
            f"{f['label']} {', '.join(map(str, value)) if isinstance(value, (list, tuple)) else value}"
        out.append(said)
    return out[:5]


# -- its views ----------------------------------------------------------------------------------


def _plots(record) -> list:
    """The views a function's result opens on, from the plots SCIMAP Pro names for it (`plotWith`)."""
    from plexora.plugins.scimap.server import views

    named = record.get("plotWith") or []
    named = [named] if isinstance(named, str) else list(named)
    wanted = {str(n).split(".", 1)[-1] for n in named}
    return [{"view": v.id, "name": lexicon.fill(v.name)} for v in views.CATALOGUE.get(TOOL, ()) if v.id == "table" or v.fn in wanted]


def _views() -> tuple:
    from plexora.plugins.scimap.server import views

    def offers(fn):
        def when(c):
            from plexora.plugins.scimap.server import catalog

            named = (catalog.offered().get(getattr(c, "function", None)) or {}).get("plotWith") or []
            named = [named] if isinstance(named, str) else named
            return f"pl.{fn}" in named or fn in named
        return when

    def on_cells(c):
        return bool(c.images) and c.label in getattr(c, "on_cells", {})

    def a_number(c):
        return getattr(c, "on_cells", {}).get(c.label) == "number" and c.group in c.columns

    def view(vid, name, hint, icon, fn, kw=None, **rest):
        return views.View(vid, name, hint, icon, fn, kw or (lambda c, o: dict(label=c.label)),
                          lambda c, o: f"{title(getattr(c, 'function', None))}: {name.lower()}",
                          when=rest.pop("when", None) or offers(fn), **rest)

    return (
        views.TABLE,
        view("volcano", "Effect and p-value", "Each row's effect against its p-value", "scatter", "volcano"),
        view("scale", "By distance", "Each pair's ratio against chance at each radius", "radii", "spatialCooccurrence",
             lambda c, o: dict(label=c.label, kind="scale")),
        view("spread", "By group", "The value in each group of cells", "violin", "violin",
             lambda c, o: dict(keys=[c.label], groupBy=c.group, imageId=c.image,
                               customColors=views._custom_colors(c, c.group)),  # noqa: SLF001
             when=a_number),
        view("signals", "Signals", "Each pair's score between cell types", "grid", "spatialCommunication"),
        view("graph", "Graph", "The groups and how they connect", "network", "paga", kind="image"),
        view("design", "Design", "How the samples fall into the groups", "grid", "cohortDesign", kind="image"),
        view("ranked", "Ranked", "The features by their association", "hbars", "featureAssociation", kind="image"),
        view("tissue", "Tissue map", "Where the cells are", "map", "spatialScatterPlot",
             lambda c, o: views._scatter(c, o, c.label),  # noqa: SLF001
             kind="embedding", when=on_cells, controls=("image", "points"), quick=("image",),
             defaults={"points": 1.0}),
    )


def install() -> None:
    """Register the step. Called once, when the plugin's server side loads."""
    registry.register(registry.Registration(
        id=TOOL,
        category="advanced", run_label="Run",
        card={"diagram": "functions", "group": "More", "line": "Any other SCIMAP Pro function, as a step."},
        form={"name": "SCIMAP Pro function", "icon": "code", "call": None,
              "summary": "Runs a SCIMAP Pro function that has no step of its own.",
              "fields": [
                  {"name": "function", "label": "Function", "kind": "function", "default": None,
                   "need": 1, "need_text": "Choose a function"},
                  {"name": "arguments", "label": "Settings", "kind": "arguments", "default": None},
                  {"name": "label", "label": "Result name", "kind": "label", "default": None}]},
        graph={"calls": [], "gives": [{"slot": "uns:{label}", "role": "table",
                                         "external": "each function names its own outputs (_outputs)"}], "next": [], "not_for": []},
        views=_views(), opens=("volcano", "scale", "signals", "graph", "ranked", "design", "spread", "table"),
        plan=plan, summarize=summarize, chips=chips, describe=describe,
        reads=("images", "coords", "pieces", "markers", "policy")))
