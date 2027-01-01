"""What a claim is, independent of how it was worded.

A claim's identity is its relation, its subject and object, its direction
and its scope -- the population, the comparison, the outcome, the modality,
the scale, the unit, the cohort, the tissue and condition -- never its free
text. Two wordings of one claim share an identity fingerprint and are the
same claim; a claim about primary tumours and the same claim about metastases
share everything but `condition` and are two claims, one a scope variant of
the other.

A claim that comes with its structure (a declared test: its row, its groups,
the way it should go) takes its identity from that structure alone
(`normalise(..., structured=True)`): its sentence is kept and never read.

`parse` is the fallback for a sentence with nothing else: it reads the
relation and direction from their words, the subject and object from the
dataset's own vocabulary (its markers, its populations, its columns and
their levels). What it does not find is `unknown` or empty, never a guess:
an unknown relation needs an unknown tier, which neither admits nor refuses
any result (`assess`). When neither a subject nor an object is recognised,
the claim's content words stand in for them, so two unrelated sentences
never collide.
"""

from __future__ import annotations

import re

from ._text import digest, tokens, words

RELATIONS = ("descriptive", "association", "difference", "proximity", "enrichment", "prediction", "mechanism",
             "causal", "unknown")
DIRECTIONS = ("up", "down", "none", "unknown")
SCOPE_FIELDS = ("population", "comparator", "outcome", "modality", "scale", "unit", "dataset", "cohort", "tissue",
                "condition", "stratum", "investigation")
IDENTITY_FIELDS = ("relation", "subject", "object", "direction", "estimand")
SCALES = ("cell", "neighbourhood", "region", "image", "sample", "patient", "cohort")
ESTIMANDS = ("difference_in_means", "proportion", "odds", "correlation", "enrichment_score", "distance",
             "hazard", "auc", "other")
TIERS = ("descriptive", "within-image", "cohort")
#: What a sentence does not say: a relation no word of it names, and the tier such a claim needs.
UNKNOWN = "unknown"
#: Scope fields that are identifiers, kept exactly as given.
VERBATIM = frozenset({"dataset", "cohort", "investigation"})

#: Words that name a relation; the strongest that appears wins (causal over association).
RELATION_WORDS = {
    "causal": ("cause", "causes", "caused", "drive", "drives", "driven", "induce", "induces", "lead", "leads",
               "result", "results", "trigger", "triggers", "promote", "promotes", "suppress", "suppresses",
               "exhaustion"),
    "mechanism": ("mechanism", "via", "through", "mediate", "mediates", "mediated", "because", "state",
                  "represent", "represents", "function"),
    "prediction": ("predict", "predicts", "predictive", "prognostic", "prognosis"),
    "proximity": ("near", "proximity", "adjacent", "close", "neighbour", "neighbor", "neighbourhood",
                  "neighborhood", "distance", "contact", "interact", "interacts", "interaction", "border", "around"),
    "enrichment": ("enriched", "enrichment", "colocalise", "colocalize", "colocalisation", "colocalization",
                   "co-localise", "co-localize", "cluster", "clustered", "aggregate"),
    "difference": ("higher", "lower", "more", "fewer", "less", "increase", "increased", "decrease", "decreased",
                   "differ", "differs", "different", "difference", "elevated", "reduced", "depleted", "greater",
                   "compared", "versus", "vs", "between"),
    "association": ("associated", "association", "correlate", "correlates", "correlated", "correlation", "linked",
                    "related", "relationship"),
}
RELATION_ORDER = ("causal", "mechanism", "prediction", "proximity", "enrichment", "difference", "association")
UP = ("higher", "more", "increase", "increased", "elevated", "greater", "enriched", "up", "upregulated", "abundant")
DOWN = ("lower", "fewer", "less", "decrease", "decreased", "reduced", "depleted", "down", "downregulated", "loss")
CONDITIONS = ("primary", "metastatic", "metastasis", "recurrent", "pretreatment", "posttreatment", "treated",
              "untreated", "naive", "baseline", "progression", "relapse")
TISSUES = ("melanoma", "lung", "breast", "colon", "colorectal", "tonsil", "lymph", "skin", "liver", "pancrea",
           "kidney", "prostate", "brain", "glioma", "ovarian", "gastric", "tumor", "tumour", "stroma", "margin")
OUTCOMES = ("response", "responder", "survival", "recurrence", "relapse", "progression", "outcome", "benefit",
            "resistance", "grade", "stage")


def _fold(text) -> str:
    return " ".join(words(text))


def _contains(haystack: list, needle: list) -> int:
    """Where the word sequence `needle` starts in `haystack`, or -1."""
    if not needle:
        return -1
    for i in range(len(haystack) - len(needle) + 1):
        if haystack[i:i + len(needle)] == needle:
            return i
    return -1


def entities(text, vocabulary: dict | None) -> list:
    """`[(position, name, kind)]`: the dataset's terms `text` mentions, in order."""
    said = words(text)
    found = []
    vocabulary = vocabulary or {}
    terms = []
    for name in vocabulary.get("markers") or ():
        terms.append((name, "marker"))
    for name in vocabulary.get("populations") or ():
        terms.append((name, "population"))
    for column, levels in (vocabulary.get("levels") or {}).items():
        terms.append((column, "column"))
        for level in levels or ():
            terms.append((f"{level}", f"level:{column}"))
    for name in vocabulary.get("extra") or ():
        terms.append((name, "term"))
    taken = set()
    for name, kind in sorted(terms, key=lambda t: -len(words(t[0]))):
        needle = words(name)
        if not needle:
            continue
        if len(needle) == 1 and len(needle[0]) < 2 and not re.search(rf"(?<![\w-]){re.escape(str(name))}(?![\w-])",
                                                                     str(text)):
            # A one-letter level ("R") counts only as written, never as an article.
            continue
        at = _contains(said, needle)
        if at < 0 or any(i in taken for i in range(at, at + len(needle))):
            continue
        taken.update(range(at, at + len(needle)))
        found.append((at, str(name), kind))
    return sorted(found)


def relationOf(text) -> str:
    said = set(words(text))
    for relation in RELATION_ORDER:
        if said & {w for w in (words(" ".join(RELATION_WORDS[relation])))}:
            return relation
    return UNKNOWN


def directionOf(text) -> str:
    said = set(words(text))
    up, down = bool(said & set(words(" ".join(UP)))), bool(said & set(words(" ".join(DOWN))))
    if up and not down:
        return "up"
    if down and not up:
        return "down"
    if {"no", "not", "unchanged", "same"} & said and not (up or down):
        return "none"
    return "unknown"


def parse(text, *, vocabulary: dict | None = None, context: dict | None = None) -> dict:
    """What a sentence says, as claim fields: `{relation, direction, subject,
    object, scope}`; anything it does not say is left empty."""
    found = entities(text, vocabulary)
    said = words(text)
    relation = relationOf(text)
    subject = found[0][1] if found else ""
    obj = ""
    comparator = ""
    for _, name, kind in found[1:]:
        if kind.startswith("level:"):
            comparator = comparator or kind.split(":", 1)[1]
            continue
        if not obj and name != subject:
            obj = name
    if found and found[0][2].startswith("level:"):
        comparator = found[0][2].split(":", 1)[1]
        subject = next((n for _, n, k in found[1:] if not k.startswith("level:")), "")
    if not obj and comparator:
        obj = comparator
    if not obj:
        outcome = next((w for w in said if w in OUTCOMES), "")
        obj = outcome
    context = context or {}
    scope = {
        "condition": " ".join(sorted({w for w in said if w in CONDITIONS})),
        "tissue": " ".join(sorted({w for w in said if any(w.startswith(t) for t in TISSUES)})),
        "comparator": comparator or "",
        "outcome": next((w for w in said if w in OUTCOMES), ""),
        "unit": str(context.get("unit_of_replication") or ""),
    }
    levels = [(at, name, kind.split(":", 1)[1]) for at, name, kind in found if kind.startswith("level:")]
    contrast = None
    for i, (_, first, column) in enumerate(levels):
        other = next((n for _, n, c in levels[i + 1:] if c == column and n != first), None)
        if other is not None:
            direction = directionOf(text)
            if direction in ("up", "down"):
                high, low = (first, other) if direction == "up" else (other, first)
                contrast = {"higher": high, "lower": low}
            break
    if contrast:
        scope["contrast"] = contrast
    if relation == "difference" and not comparator and context.get("group_by"):
        scope["comparator"] = str(context["group_by"])
        obj = obj or str(context["group_by"])
    return {"relation": relation, "direction": directionOf(text), "subject": subject, "object": obj,
            "scope": {k: v for k, v in scope.items() if v}}


def requiredTier(relation: str, scope: dict) -> str:
    """The evidence tier a claim needs: a comparison between groups of
    independent units needs a cohort test; a spatial relation inside an image
    a within-image one; a description, a description; a relation nobody
    stated, `unknown`."""
    if relation in ("difference", "prediction", "causal") or (scope or {}).get("comparator"):
        return "cohort"
    if relation in ("association", "mechanism") and (scope or {}).get("outcome"):
        return "cohort"
    if relation in ("proximity", "enrichment", "association", "mechanism"):
        return "within-image"
    return UNKNOWN if relation == UNKNOWN else "descriptive"


def _clean(scope: dict | None) -> dict:
    out = {}
    for name in SCOPE_FIELDS:
        value = (scope or {}).get(name)
        if value in (None, "", [], {}):
            continue
        out[name] = _fold(value) if isinstance(value, str) and name not in VERBATIM else value
    for name, value in (scope or {}).items():
        if name not in SCOPE_FIELDS and name not in out and value not in (None, "", [], {}):
            out[name] = value
    return out


def scopeFingerprint(scope: dict | None) -> str:
    return digest(_clean(scope), 8)


def identityFingerprint(fields: dict) -> str:
    subject, obj = _fold(fields.get("subject") or ""), _fold(fields.get("object") or "")
    core = {"relation": fields.get("relation") or UNKNOWN, "subject": subject, "object": obj,
            "direction": fields.get("direction") or "unknown", "estimand": fields.get("estimand") or "",
            "scope": _clean(fields.get("scope"))}
    if not subject and not obj:
        core["words"] = sorted(set(tokens(fields.get("text") or "")))
    return digest(core, 12)


def normalise(text: str, fields: dict | None = None, *, vocabulary: dict | None = None,
              context: dict | None = None, modality: str = "", structured: bool = False) -> dict:
    """The claim record a store keeps: parsed fields overlaid by `fields` (a
    person's or a checked packet's), with its fingerprints. `structured`:
    `fields` is the whole claim (a declared test's), and the text is not read."""
    parsed = {"relation": UNKNOWN, "direction": "unknown", "subject": "", "object": "", "scope": {}} if structured \
        else parse(text, vocabulary=vocabulary, context=context)
    given = {k: v for k, v in (fields or {}).items() if v not in (None, "")}
    scope = {**parsed["scope"], **(given.get("scope") or {})}
    if modality and not scope.get("modality"):
        scope["modality"] = modality
    relation = given.get("relation") or parsed["relation"]
    if relation not in RELATIONS:
        relation = parsed["relation"]
    direction = given.get("direction") or parsed["direction"]
    if direction not in DIRECTIONS:
        direction = "unknown"
    out = {"text": text, "relation": relation, "direction": direction,
           "subject": str(given.get("subject") or parsed["subject"] or ""),
           "object": str(given.get("object") or parsed["object"] or ""),
           "estimand": str(given.get("estimand") or ""), "scope": _clean(scope)}
    out["normalized"] = " ".join(x for x in (out["subject"], out["relation"], out["object"], out["direction"]) if x)
    out["tokens"] = sorted(set(tokens(text)) | set(tokens(out["subject"])) | set(tokens(out["object"])))
    out["scope_fp"] = scopeFingerprint(out["scope"])
    out["identity_fp"] = identityFingerprint(out)
    out["required_tier"] = given.get("required_tier") if given.get("required_tier") in TIERS else \
        requiredTier(relation, out["scope"])
    out["modality"] = str(scope.get("modality") or "")
    return out


def scopeRelation(a: dict | None, b: dict | None) -> str:
    """`equal`, `narrower` (a adds to b), `broader` (b adds to a), `variant`
    (they disagree on a field both set) or `disjoint` (both add something)."""
    a, b = _clean(a), _clean(b)
    shared = set(a) & set(b)
    if any(a[k] != b[k] for k in shared):
        return "variant"
    if a == b:
        return "equal"
    if set(a) > set(b):
        return "narrower"
    if set(b) > set(a):
        return "broader"
    return "disjoint"


def sameProposition(a: dict, b: dict) -> bool:
    """Whether two claims say the same thing about the same terms, whatever their scope."""
    return (a.get("relation") == b.get("relation") and _fold(a.get("subject") or "") == _fold(b.get("subject") or "")
            and _fold(a.get("object") or "") == _fold(b.get("object") or "") and bool(a.get("subject")))


def short(scope: dict | None) -> str:
    clean = _clean(scope)
    return "; ".join(f"{k} {v}" for k, v in clean.items())[:160]
