"""What a marker, a gene, a cell lineage and a transcriptional program correspond to.

A versioned layer the investigation consults and never treats as evidence:
`mappings.json` (`scimappro/_ontology/`) ships a seed (protein marker <-> genes with a curatorial
confidence, lineages with the markers that define them, programs with the
genes that define them and the proteins that can stand in for them,
compartments), copied into each workspace's store on open (`sync`); a
person can add or override rows (`add`, source `workspace`), which a seed
update never replaces. A lineage carries its Cell Ontology term (`cl_id`,
`cl_label`, `cl_note` in the row's `extra`), checked against the bundled
release (`scimappro._ontology.ontology`); what reads lineages and markers reads them through
`entries`, so a person's row counts wherever the seed's would.

A correspondence below `MAPPING_MIN_CONFIDENCE` is never used on its own: a
claim about PD-L1 finds evidence on a `CD274` feature because the two are
one gene at 0.95, but nothing links a pan-cytokeratin claim to a KRT8 row.
"""

from __future__ import annotations

from ._text import digest, words

#: Names that are the shipped seed's own; read from SCIMAP Pro on first use, so importing this does not load it.
_SEED = ("CELL_ONTOLOGY", "KINDS")


def __getattr__(name):
    if name in _SEED:
        from .. import _scimappro

        return getattr(_scimappro, name)
    raise AttributeError(name)


def seed() -> dict:
    """The shipped seed (`mappings.json`)."""
    from .. import _scimappro

    return _scimappro.seed()


def seedRows() -> list:
    """The shipped seed as mapping rows."""
    from .. import _scimappro

    return _scimappro.seedRows()


def entries(reader, kind: str) -> list:
    """Every row of `kind`: the store's (workspace rows win), else the shipped seed's."""
    from .. import _scimappro

    return _scimappro.entries(reader, kind)

MAPPING_MIN_CONFIDENCE = 0.7
#: Modality names, as the registry, the dataset card and the context write them, by family.
FAMILIES = {"imaging": "imaging", "multiplexed imaging": "imaging", "protein": "imaging", "codex": "imaging",
            "cycif": "imaging", "imc": "imaging", "mibi": "imaging",
            "scrnaseq": "scrna", "scrna": "scrna", "rna": "scrna", "single-cell rna": "scrna", "scrna-seq": "scrna",
            "transcriptomics": "scrna", "spatialtranscriptomics": "st", "spatial transcriptomics": "st",
            "visium": "st", "xenium": "st", "merfish": "st", "cosmx": "st"}
MEASUREMENT = {"imaging": "protein", "scrna": "rna", "st": "rna"}


def family(modality) -> str:
    text = str(modality or "").strip().lower()
    if text in FAMILIES:
        return FAMILIES[text]
    for name, fam in FAMILIES.items():
        if name in text:
            return fam
    return text or "unknown"


def measurementOf(modality) -> str:
    return MEASUREMENT.get(family(modality), "unknown")


def datasetModality(hint: str | None, *, spatial: bool, context: str | None = None) -> str:
    """The modality of a dataset: the study context's, else the card's hint."""
    if context:
        fam = family(context)
        return {"imaging": "imaging", "scrna": "scRNASeq", "st": "spatialTranscriptomics"}.get(fam, "unknown")
    if hint == "imaging":
        return "imaging"
    if hint == "transcriptomics":
        return "spatialTranscriptomics" if spatial else "scRNASeq"
    return "unknown"


def states() -> list:
    """The states vocabulary (`mappings.json` `states`: proliferating, hypoxic, exhausted ...): what a
    population's name may say beside its identity."""
    return [str(state) for state in seed().get("states") or ()]


def stateAliases() -> dict:
    """Other spellings of a state (`mappings.json` `state_aliases`): "IFN-stimulated" and "ISG-high" say
    IFN-responsive, "cycling" says proliferating."""
    return {str(state): [str(a) for a in spellings] for state, spellings in (seed().get("state_aliases") or {}).items()}


def stateOf(name, vocabulary=None) -> list:
    """The states `name` says, from the vocabulary: each of a state's words, or of one of its other
    spellings (`stateAliases`), matched by a word of the name that starts as it does ("Proliferating
    epithelial" and "proliferative" are proliferating, "IFN-stimulated monocytes" IFN-responsive);
    none for a name that says only an identity ("Slug+ tumor cells")."""
    import re

    said = [w for w in re.split(r"[^0-9a-z]+", str(name or "").lower()) if w]
    aliases = stateAliases()
    out = []
    for state in vocabulary if vocabulary is not None else states():
        for spelling in [state, *aliases.get(state, ())]:
            parts = [w for w in re.split(r"[^0-9a-z]+", spelling.lower()) if w]
            stems = [w[:max(4, len(w) - 3)] for w in parts]
            if parts and all(any(word.startswith(stem) for word in said) for stem in stems):
                out.append(state)
                break
    return sorted(out)


def sync(tx) -> int:
    """Bring the store's seed rows up to the shipped seed; workspace rows win."""
    made = 0
    for row in seedRows():
        held = tx.mapping(row["id"])
        if held is not None and (held.get("source") == "workspace" or held.get("seed_version") == row["seed_version"]):
            continue
        tx.emit("mapping.added", row)
        made += 1
    return made


def add(tx, fields: dict, *, by: dict) -> dict:
    """A person's mapping (or a correction of a seed row). A lineage's `markers_any` and Cell Ontology
    fields may be given at the top level; they are kept in the row's `extra`."""
    if (by or {}).get("kind") != "person":
        raise PermissionError("only a person adds a mapping")
    from .. import _scimappro

    kinds, cell_ontology = _scimappro.KINDS, _scimappro.CELL_ONTOLOGY
    kind = fields.get("kind") or "marker"
    if kind not in kinds:
        raise ValueError(f"a mapping's kind is one of {list(kinds)}")
    canonical = str(fields.get("canonical") or "").strip()
    if not canonical:
        raise ValueError("a mapping needs its canonical name")
    extra = dict(fields.get("extra") or {})
    extra.update({k: fields[k] for k in ("markers_any", *cell_ontology) if fields.get(k) is not None})
    row = {"id": fields.get("id") or f"w:{digest([kind, canonical], 4)}", "kind": kind, "canonical": canonical,
           "aliases": [str(a) for a in fields.get("aliases") or ()], "protein": [str(a) for a in fields.get("protein")
                                                                                  or ()],
           "gene": [str(a) for a in fields.get("gene") or ()], "parent": fields.get("parent"),
           "confidence": float(fields.get("confidence") if fields.get("confidence") is not None else 0.9),
           "provenance": str(fields.get("provenance") or f"added by {by.get('name')}"), "source": "workspace",
           "seed_version": None, "extra": extra}
    tx.emit("mapping.added", row)
    return row


def _key(name) -> str:
    from .store import _aliasKey

    return _aliasKey(name)


def resolve(reader, name, kind: str | None = None) -> dict | None:
    """The mapping a name means (a workspace row before a seed row), or None."""
    if not name:
        return None
    found = reader.mappingsByAlias(_key(name), kind)
    if not found and " " in str(name):
        found = reader.mappingsByAlias(_key(" ".join(words(name))), kind)
    return found[0] if found else None


def aliasesFor(reader, claim: dict) -> list:
    """Every name a claim's subject or object goes by, at or above the floor."""
    out = []
    for term in (claim.get("subject"), claim.get("object")):
        found = resolve(reader, term)
        if found is None or float(found.get("confidence") or 0) < MAPPING_MIN_CONFIDENCE:
            continue
        out += [found["canonical"], *(found.get("aliases") or ()), *(found.get("protein") or ()),
                *(found.get("gene") or ())]
    return sorted(set(out))


def isState(reader, claim: dict) -> bool:
    """Whether a claim's subject or object is a transcriptional program (an RNA-defined state)."""
    return any((resolve(reader, t) or {}).get("kind") == "program" for t in (claim.get("subject"),
                                                                             claim.get("object")) if t)


def correspondences(reader, name, *, to: str) -> list:
    """`[{name, confidence, via}]`: what `name` is measured as in `to` (`rna` or `protein`)."""
    found = resolve(reader, name)
    if found is None:
        return []
    confidence = float(found.get("confidence") or 0)
    if found["kind"] == "marker":
        names = found.get("gene") if to == "rna" else [found["canonical"], *(found.get("protein") or ())]
        return [{"name": n, "confidence": confidence, "via": found["id"]} for n in names or ()]
    if found["kind"] == "program":
        extra = found.get("extra") or {}
        if to == "rna":
            return [{"name": n, "confidence": confidence, "via": found["id"]} for n in found.get("gene") or ()]
        return [{"name": n, "confidence": float(extra.get("proxy_confidence") or 0), "via": found["id"]}
                for n in extra.get("protein_proxies") or ()]
    if found["kind"] == "lineage":
        markers = (found.get("extra") or {}).get("markers_any") or []
        if to == "protein":
            return [{"name": n, "confidence": confidence, "via": found["id"]} for n in markers]
        out = []
        for marker in markers:
            out += correspondences(reader, marker, to="rna")
        return out
    return []


def measurable(reader, observables, measured, *, measurement: str = "protein") -> tuple[list, list]:
    """`(measured, missing)`: which observables the measured set has, by name
    or by an alias of the same measurement (protein names for a panel, gene
    symbols for RNA) at the floor."""
    have = {_key(m) for m in measured or ()}
    yes, no = [], []
    for name in observables or ():
        names = {_key(name)}
        found = resolve(reader, name)
        if found is not None and float(found.get("confidence") or 0) >= MAPPING_MIN_CONFIDENCE:
            same = (found.get("gene") or []) if measurement == "rna" else \
                [*(found.get("aliases") or ()), *(found.get("protein") or ())]
            names |= {_key(n) for n in [found["canonical"], *same]}
        (yes if names & have else no).append(name)
    return yes, no
