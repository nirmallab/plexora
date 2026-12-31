"""The profile of a study, read by code from what is already written down.

    modality, tissue, disease, species   what the cells are and how they were measured
    design    {unit, units, samples, groups: {column: {level: samples}}, patients_per_group: {column: {level: units}},
              batches}
    panel     {n, markers, covered, missing, unclear}: the markers against the marker graph

Each field is `{"value", "from", "why"}`. `from` says how far to trust it:

    data       the file or a sample column says it
    person     a person said it (`store.set_field`); never replaced by a reading
    inferred   read from words written for something else (the objective, a title), or not known (`value` None)

`infer` takes plain dicts: `facts` as `host.Workbench.facts()` gives them (`record.journal.facts`), `samples` as
`{image: {column: value}}`. A disease is never read from the tissue, nor a tissue from the disease: melanoma is
also in lymph nodes, so where nothing says it the field stays empty (`coverage` asks).
"""

from __future__ import annotations

import re

from . import _graph
from ._say import american

FIELDS = ("modality", "tissue", "disease", "species", "design", "panel")
MODALITIES = ("imaging", "spatialTranscriptomics", "scRNASeq")
MODALITY_WORDS = {"imaging": "multiplexed imaging", "spatialTranscriptomics": "spatial transcriptomics",
                  "scRNASeq": "single-cell RNA"}
SPECIES = {"human": ("human", "humans", "patient", "patients", "homo sapiens"),
           "mouse": ("mouse", "mice", "murine", "mus musculus")}

#: Columns that say which patient a sample is from.
UNIT = re.compile(r"patient|donor|subject|participant|individual|mouse|animal|case|_id$|^id$", re.I)
#: Columns named for how the samples were made, not for what they are.
TECHNICAL = re.compile(r"batch|slide|scanner|(?:^|_)run(?:$|_|\d)|plate|chip|tma|stain(?:ing)?_?(?:day|date|lot|run)|"
                       r"(?:scan|acquisition|processing|collection)_?(?:day|date)|^date$|operator|instrument|(?:^|_)lot$",
                       re.I)
#: Columns that describe a patient, so a value held by one patient alone still makes a group.
TRAIT = re.compile(r"site|location|region|organ|tissue|side$|stage|grade|type|status|group|arm$|class|cohort|sex|gender|"
                   r"response|treat|condition|diagnos|histolog", re.I)
#: Columns whose values say what the tissue is or has.
STATES_IT = re.compile(r"tissue|organ|site|anatom|location|disease|diagnos|histolog|cancer|tumou?r|indication|patholog|"
                       r"specimen|biopsy|condition|subtype", re.I)
SPECIES_COLUMN = re.compile(r"species|organism", re.I)
#: Antibodies raised only against the mouse's own protein.
MOUSE_ONLY = re.compile(r"^(?:ly-?6[a-z]?|f4/?80|b220|cd45\.[12]|gr-?1|ter-?119|nk1\.1|h-?2k[bd]?)$", re.I)
MOST_GROUPS = 8
MOST_NAMED = 4
#: A panel longer than this is a gene list: only what the marker graph knows of it is kept by name.
MOST_MARKERS = 400
#: Gene symbols needed before their case says a species.
SYMBOLS = 50


def field(value, by: str, why: str = "") -> dict:
    return {"value": value, "from": by, "why": why}


def infer(facts, samples, objective: str = "", markers=None) -> dict:
    """The profile. `markers`: the marker graph, loaded when None is given."""
    facts, objective = dict(facts or {}), " ".join(str(objective or "").split())
    graph = markers if markers is not None else _graph.load()
    rows = _rows(facts, samples)
    measured = modality(facts)
    tissue, disease = _contexts(facts, rows, objective, graph)
    return {"modality": measured, "tissue": tissue, "disease": disease,
            "species": _species(facts, rows, objective, measured["value"]), "design": _design(facts, rows),
            "panel": _panel(facts, measured["value"], graph)}


# -- the sample details ------------------------------------------------------------------------------


def _said(value) -> str:
    text = " ".join(str(value if value is not None else "").split())
    return "" if text.casefold() in ("nan", "none", "na", "n/a", "<na>") else text


def _rows(facts, samples) -> dict:
    """`{image: {column: text}}`: every image of the data, a blank left out, the patient the host knows filled in."""
    images = [str(i) for i in facts.get("sample_ids") or ()]
    given = {str(k): v or {} for k, v in (samples or {}).items()}
    out = {}
    for image in images or list(given):
        out[image] = {str(c): text for c, v in given.get(image, {}).items() if (text := _said(v))}
    column, patients = facts.get("patient_column"), facts.get("patients") or {}
    for image, row in out.items():
        if column and _said(patients.get(image)):
            row.setdefault(str(column), _said(patients[image]))
    return out


def _columns(rows) -> dict:
    """`{column: {image: text}}`, in the order the columns are first met."""
    out: dict = {}
    for image, row in rows.items():
        for column, text in row.items():
            out.setdefault(column, {})[image] = text
    return out


def _count(values) -> dict:
    """`{value: how many}`, the most common first, ties by name."""
    held: dict = {}
    for value in values:
        held[value] = held.get(value, 0) + 1
    return dict(sorted(held.items(), key=lambda kv: (-kv[1], str(kv[0]))))


def _images(n: int) -> str:
    return f"{n} image{'' if n == 1 else 's'}"


# -- what the cells are --------------------------------------------------------------------------------


def modality(facts) -> dict:
    found = facts.get("modality")
    if found not in MODALITIES:
        return field(None, "inferred", "nothing in the data says how it was measured")
    out = field(found, "data", "read from the data")
    if facts.get("resolution") in ("cell", "spot", "bin"):
        out["resolution"] = facts["resolution"]
    return out


def _contexts(facts, rows, objective, graph) -> tuple:
    """The tissue and the disease: the sample columns that say them, else the objective, else the study's title."""
    if graph is None:
        missing = field(None, "inferred", "the marker graph is not installed, so no tissue could be recognized")
        return missing, dict(missing)
    found: dict = {"tissue": {}, "disease": {}}

    def add(context, column, n):
        of = found["tissue" if _graph.is_tissue(graph, context) else "disease"]
        held = of.setdefault(context, {"n": 0, "column": column})
        if held["column"] == column:
            held["n"] += n

    columns = {c: _count(v.values()) for c, v in _columns(rows).items() if not TECHNICAL.search(c)}
    if not columns:
        # One image with no sample table: a column of the cells may still say it, never the one that names cell types.
        columns = {c: {str(v): len(rows) or 1 for v in levels} for c, levels in (facts.get("levels") or {}).items()
                   if STATES_IT.search(c) and c != facts.get("phenotype_column") and len(levels) == 1}
    for column in sorted(columns, key=lambda c: not STATES_IT.search(c)):
        named = bool(STATES_IT.search(column))
        if not named and column in (facts.get("sample_column"), facts.get("patient_column")):
            continue
        for value, n in columns[column].items():
            for context, _ in _graph.contexts_in(graph, value, acronyms=named, general=named):
                add(context, column, n)
    asked = {"tissue": [], "disease": []}
    for text, where in ((objective, "the objective"), (facts.get("label"), "the study's title")):
        for context, said in _graph.contexts_in(graph, text, acronyms=where == "the objective", general=False):
            asked["tissue" if _graph.is_tissue(graph, context) else "disease"].append((context, said, where))
    out = []
    for name in ("tissue", "disease"):
        if found[name]:
            # The narrowest first: a column of subtypes says more than one that says "tumor".
            wider = {w for c in found[name] for w in graph.context_chain(c)[1:]}
            held = {c: h for c, h in found[name].items() if c not in wider}
            kept = sorted(held, key=lambda c: (-held[c]["n"], c))[:MOST_NAMED]
            why = "; ".join(f"{_graph.shown(c)} in {_images(held[c]['n'])} (column {held[c]['column']})" for c in kept)
            out.append(field(_one([_graph.shown(c) for c in kept]), "data", why))
        elif asked[name]:
            where = asked[name][0][2]
            kept = [(c, said) for c, said, at in asked[name] if at == where][:MOST_NAMED]
            why = f"{where} says " + " and ".join(f'"{said}"' for _, said in kept)
            out.append(field(_one([_graph.shown(c) for c, _ in kept]), "inferred", why))
        else:
            out.append(field(None, "inferred", f"no sample column and no word of the objective names a {name}"))
    return out[0], out[1]


def _one(values):
    return values[0] if len(values) == 1 else values


def _species(facts, rows, objective, modality) -> dict:
    if _said(facts.get("species")):
        return field(_species_of(facts["species"]) or _said(facts["species"]), "data", "read from the data")
    columns = _columns(rows)
    for column, held in columns.items():
        if SPECIES_COLUMN.search(column):
            values = [_species_of(v) or v for v in _count(held.values())]
            return field(_one(list(dict.fromkeys(values))[:MOST_NAMED]), "data", f"the column {column} says it")
    names = [str(m) for m in facts.get("markers") or ()]
    if modality in ("spatialTranscriptomics", "scRNASeq"):
        # Human symbols are written in capitals, mouse symbols with one: CD3E, Cd3e.
        symbols = [n for n in names if len(re.sub(r"[^A-Za-z]", "", n)) >= 3]
        if len(symbols) >= SYMBOLS:
            capitals = sum(1 for n in symbols if n == n.upper()) / len(symbols)
            title = sum(1 for n in symbols if n[0].isupper() and n[1:] == n[1:].lower()) / len(symbols)
            if capitals >= .8 or title >= .8:
                return field("human" if capitals >= .8 else "mouse", "data", "the gene symbols are written that way")
    mouse = [n for n in names if MOUSE_ONLY.match(n)]
    if mouse:
        return field("mouse", "inferred", f"the panel has {', '.join(mouse[:3])}, which stain mouse cells")
    said = _species_of(objective)
    if said:
        return field(said, "inferred", "the objective says so")
    for column in columns:
        if UNIT.search(column) and (said := _species_of(column.replace("_", " "))):
            return field(said, "inferred", f"the samples are in a column named {column}")
    return field(None, "inferred", "nothing names a species")


def _species_of(text) -> str | None:
    words = f" {' '.join(re.findall(r'[a-z]+', str(text or '').casefold()))} "
    # Mouse first: "a mouse model of the human disease" is mouse tissue.
    return next((s for s in ("mouse", "human") if any(f" {w} " in words for w in SPECIES[s])), None)


# -- the design -----------------------------------------------------------------------------------------


def _numeric(values) -> bool:
    try:
        [float(v) for v in values]
    except ValueError:
        return False
    return True


def _design(facts, rows) -> dict:
    columns = _columns(rows)
    image = facts.get("sample_column")
    unit = facts.get("patient_column")
    if not unit and facts.get("unit") and facts["unit"] != image:
        unit = facts["unit"]
    if not unit:
        unit = next((c for c, held in columns.items() if c != image and UNIT.search(c) and not TECHNICAL.search(c)
                     and len(held) == len(rows)), None)
    # Counted by a column the sample details do not hold: the images are counted, and it is said.
    who = columns.get(str(unit)) if unit else None
    counted = who if who and len(who) == len(rows) else {i: i for i in rows}
    groups, patients, batches = {}, {}, []
    first = [str(facts["group_by"])] if facts.get("group_by") else []
    for column in dict.fromkeys([*first, *columns]):
        held = columns.get(column) or {}
        levels = _count(held.values())
        if column in (unit, image) or not 1 < len(levels) <= MOST_GROUPS:
            if TECHNICAL.search(column) and len(levels) > 1:
                batches.append(column)
            continue
        if TECHNICAL.search(column):
            batches.append(column)
            continue
        if column not in first:
            if UNIT.search(column) or (_numeric(levels) and len(levels) > 2 and not TRAIT.search(column)):
                continue
            if len(levels) >= len(set(counted.values())) and not TRAIT.search(column):
                continue  # a value for every patient is a name or a measurement
        groups[column] = levels
        patients[column] = {level: len({counted[i] for i, v in held.items() if v == level}) for level in levels}
    n = len(set(counted.values()))
    value = {"unit": str(unit) if unit else image, "units": n, "samples": len(rows), "groups": groups,
             "patients_per_group": patients, "batches": batches}
    if unit and counted is who:
        why = f"{_images(len(rows))} from {n} different values of {unit}"
    elif unit:
        why = f"{_images(len(rows))}; the sample details do not give {unit} for each, so images are counted"
    else:
        why = f"{_images(len(rows))}; no column names the patient, so each image counts as one"
    return field(value, "data", why)


# -- the panel --------------------------------------------------------------------------------------------


def _panel(facts, modality, graph) -> dict:
    names = list(dict.fromkeys(str(m) for m in facts.get("markers") or ()))
    genes = modality in ("spatialTranscriptomics", "scRNASeq")
    found = _graph.read_panel(graph, names, genes=genes or len(names) > MOST_MARKERS)
    covered = list(found["ids"])
    value = {"n": len(names), "markers": names if len(names) <= MOST_MARKERS else covered, "covered": covered,
             "missing": found["missing"], "unclear": found["unclear"]}
    if graph is None:
        why = "the marker graph is not installed, so no marker could be looked up"
    elif genes:
        why = "genes, read by symbol; most genes name no cell type, so one the marker graph lacks is not a gap"
    else:
        why = "each marker's name read with the marker graph"
    return field(value, "data", why)


# -- in words ---------------------------------------------------------------------------------------------


def _named(profile, name, nothing) -> str:
    held = (profile or {}).get(name) or {}
    value = held.get("value")
    if not value:
        return f"no {name}" if held.get("from") == "person" else nothing
    text = MODALITY_WORDS.get(value, value) if isinstance(value, str) else " and ".join(str(v) for v in value)
    return f"{american(text)} (not confirmed)" if held.get("from") == "inferred" else american(text)


def _labeled(profile, name, nothing) -> str:
    """A known disease or tissue with its field named ("tissue: colorectal cancer"): one value alone reads as either."""
    said = _named(profile, name, nothing)
    return f"{name}: {said}" if ((profile or {}).get(name) or {}).get("value") else said


def lines(profile) -> list:
    """The profile in three lines: what it is, how it was sampled, what was measured."""
    if not profile:
        return []
    design = (profile.get("design") or {}).get("value") or {}
    panel = (profile.get("panel") or {}).get("value") or {}
    first = "Data: " + ", ".join([_named(profile, "modality", "kind of data not known"),
                                  _labeled(profile, "disease", "disease not known"),
                                  _labeled(profile, "tissue", "tissue not known"),
                                  _named(profile, "species", "species not known")]) + "."
    samples, units = design.get("samples") or 0, design.get("units") or 0
    named = bool(UNIT.search(str(design.get("unit") or "")))
    said = [f"Design: {_images(samples)}" + (f", counted by {design.get('unit')}: {units}" if units and units != samples
                                             else ", one per patient" if named else ", no patient named") + "."]
    for column, levels in list((design.get("patients_per_group") or {}).items())[:3]:
        counted = f" by {design['unit']}" if units != samples else ""
        said.append(f"{column}{counted}: " + ", ".join(f"{level} {n}" for level, n in levels.items()) + ".")
    if design.get("batches"):
        said.append(f"Batches: {', '.join(design['batches'][:4])}.")
    third = f"Panel: {panel.get('n') or 0:,} {'marker' if _imaging(profile) else 'gene'}{'' if panel.get('n') == 1 else 's'}"
    unknown = [*(panel.get("missing") or ()), *(panel.get("unclear") or ())]
    if unknown:
        more = f" and {len(unknown) - 5} more" if len(unknown) > 5 else ""
        third += f"; the marker graph cannot read {', '.join(unknown[:5])}{more}"
    return [first, " ".join(said), third + "."]


def _imaging(profile) -> bool:
    return ((profile or {}).get("modality") or {}).get("value") not in ("spatialTranscriptomics", "scRNASeq")


__all__ = ["FIELDS", "MODALITIES", "field", "infer", "lines", "modality"]
