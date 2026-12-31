"""Which datasets are the same patients, and how sure that is.

Every dataset a workspace opens is registered as a cohort: its identity, its
sample column and sample ids, its modality, what it measures, and a bounded
profile of what it is (`profileOf`). Two cohorts are related by one of

    matched_same_specimen  the same file's content (inferred)
    serial_section         adjacent sections of the same blocks (declared)
    matched_patient        nearly all sample ids shared (inferred)
    partially_matched      some sample ids shared (inferred)
    similar_cohort         comparable patients, not the same (declared)
    independent_cohort     unrelated patients (declared)
    unknown                nothing says (the default; a person is asked)

Only a person declares serial sections, similarity or independence; what
shared ids or identical content show is inferred. The cohort family -- the
union of same-specimen, serial-section and matched-patient relations -- is
what an independence group is keyed on, so the same patients measured twice
are one group of evidence, not two.

Two kinds of knowing are kept apart. Identical content and literal shared
sample ids are deterministic (`infer`, basis `inferred`) and set the
relationship at once. Everything else two profiles have in common -- the
panel, the columns and their levels, sample ids written the same way, files
side by side, the question -- is a similarity (`similarity`, basis
`proposed`): every feature recorded with its value, weight and detail, a
`cohort_proposals` row, and one `cohort_relationship` consultation carrying
the suggested answer. A proposal changes no matchedness, no cohort family and
no `transfer.classify`; only a person deciding it does (`decideProposal`,
which declares).
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import PurePath

from . import consult as _consult
from ._text import digest

MATCHEDNESS = ("matched_same_specimen", "serial_section", "matched_patient", "partially_matched", "similar_cohort",
               "independent_cohort", "unknown")
DECLARED_ONLY = ("serial_section", "similar_cohort", "independent_cohort")
FAMILY = ("matched_same_specimen", "serial_section", "matched_patient")
SHARED_IDS_MATCHED = 0.9
MAX_IDS = 200
SYSTEM = {"kind": "system", "name": "scimappro"}

#: What `similarity` weighs. The score is the weighted mean over the features
#: both profiles have (the weights renormalise); a weight of 0 is recorded and
#: read by a rule, never scored.
WEIGHTS = {"same_modality": 0.10, "same_resolution": 0.05, "same_platform": 0.10, "feature_overlap": 0.25,
           "column_overlap": 0.10, "shared_levels": 0.15, "sample_id_pattern": 0.10, "same_source_dir": 0.05,
           "same_stem": 0.05, "question_overlap": 0.05, "cell_count_ratio": 0.0, "shared_ids": 0.0,
           "normalised_shared_ids": 0.0}
#: A panel this small shares markers by chance: its overlap counts half, with a caveat.
SMALL_PANEL = 12
#: The rules, in the order they are read.
NORMALISED_MATCHED = SHARED_IDS_MATCHED      # ids equal once case, separators and leading zeros are set aside
MIN_COVERAGE = 0.5                           # less of the weight than this in both profiles: too little to compare
SERIAL_FEATURES = 0.9                        # side by side, the same panel, ids written alike, none shared
SERIAL_PATTERN = 0.8
SIMILAR_AT = 0.6                             # the same modality and at least this score
INDEPENDENT_AT = 0.3                         # at most this score
#: Only tissue is cut into sections.
SECTIONED = ("imaging", "spatialTranscriptomics")
#: The consultation's option (`consult.WORDING["cohort_relationship"]`) each proposal suggests.
SUGGESTED = {"matched_patient": "Same patients", "serial_section": "Serial sections",
             "similar_cohort": "Similar cohort", "independent_cohort": "Independent cohort"}
WHY = {
    "matched_patient": "Their sample ids match once case, separators and leading zeros are set aside ({because}). "
                       "Same patients is suggested; nothing changes until you say.",
    "serial_section": "No sample ids are shared, but the files sit side by side with the same panel and sample ids "
                      "written the same way ({because}). Serial sections is suggested; nothing changes until you say.",
    "similar_cohort": "No shared sample ids say these are the same patients, but the datasets are alike (similarity "
                      "{score}: {because}). Similar cohort is suggested; nothing changes until you say.",
    "independent_cohort": "No shared sample ids, and little else in common (similarity {score}: {because}). "
                          "Independent cohort is suggested; nothing changes until you say.",
}
#: The profile's bounds.
MAX_FEATURES = 400
MAX_COLUMNS = 200
MAX_LEVEL_COLUMNS = 12
MAX_LEVELS = 40
MAX_PATTERNS = 20
MAX_QUESTION = 40

_METAL = re.compile(r"(?:^|(?<=[\s_(\[]))\d*[A-Z][a-z]?\d{2,3}Di(?=[\s_)\]]|$)")
_LETTER = re.compile(r"[A-Za-z]")


# -- registering ------------------------------------------------------------------------------------


def register(tx, dataset: str, facts: dict) -> dict | None:
    """Register (or update) `dataset` as a cohort from its facts; relate it
    to the cohorts already there, and propose what their profiles suggest
    where nothing deterministic does. The row, or None when nothing changed."""
    ids = sorted(str(s) for s in facts.get("sample_ids") or ())
    row = {"dataset": dataset, "identity_fp": facts.get("identity_fp") or dataset,
           "label": facts.get("label") or dataset, "source": facts.get("source"),
           "sample_column": facts.get("sample_column"), "sample_ids_fp": digest(ids, 8), "sample_ids": ids[:MAX_IDS],
           "n_samples": len(ids), "modality": facts.get("modality") or "unknown",
           "measurement": facts.get("measurement") or "unknown", "measured": sorted(facts.get("measured") or ())[:400],
           "profile": profileOf(facts)}
    before = tx.cohort(dataset)
    if before is not None and all(before.get(k) == row[k] for k in ("identity_fp", "sample_ids_fp", "modality")) \
            and sorted(before.get("measured") or ()) == row["measured"] \
            and digest(before.get("profile") or {}, 8) == digest(row["profile"], 8):
        return None
    tx.emit("cohort.registered", row)
    for other in tx.cohorts():
        if other["dataset"] == dataset:
            continue
        existing = tx.relationship(dataset, other["dataset"])
        if existing is not None and existing["basis"] == "declared":
            continue
        matched, confidence, evidence = infer(row, other)
        tx.emit("cohort.related", {"id": f"cr_{digest(sorted([dataset, other['dataset']]), 5)}", "a": dataset,
                                   "b": other["dataset"], "matchedness": matched, "basis": "inferred",
                                   "confidence": confidence, "evidence": evidence, "by": SYSTEM})
        if matched in ("unknown", "partially_matched"):
            propose(tx, row, other)
        else:
            for held in tx.cohortProposals(dataset, other["dataset"], state="open"):
                _supersede(tx, held, why=matched)
    return row


def infer(a: dict, b: dict) -> tuple[str, float, dict]:
    """What content identity and literal shared sample ids show, and nothing else."""
    if a["identity_fp"] == b["identity_fp"]:
        return "matched_same_specimen", 0.95, {"why": "identical content"}
    idsA, idsB = set(a.get("sample_ids") or ()), set(b.get("sample_ids") or ())
    shared = idsA & idsB
    if shared:
        share = len(shared) / max(1, min(len(idsA), len(idsB)))
        if share >= SHARED_IDS_MATCHED:
            return "matched_patient", round(share, 3), {"shared": len(shared)}
        return "partially_matched", round(share, 3), {"shared": len(shared)}
    return "unknown", 0.0, {"why": "no shared sample ids"}


def declare(tx, a: str, b: str, matchedness: str, *, by: dict, evidence: dict | None = None) -> dict:
    if matchedness not in MATCHEDNESS:
        raise ValueError(f"matchedness is one of {list(MATCHEDNESS)}, not {matchedness!r}")
    if matchedness in DECLARED_ONLY and (by or {}).get("kind") != "person":
        raise PermissionError(f"only a person may declare two cohorts {matchedness.replace('_', ' ')}")
    payload = {"id": f"cr_{digest(sorted([a, b]), 5)}", "a": a, "b": b, "matchedness": matchedness,
               "basis": "declared", "confidence": 1.0, "evidence": dict(evidence or {}), "by": by}
    tx.emit("cohort.related", payload)
    return payload


def matchedness(reader, a: str, b: str) -> str:
    if a == b:
        return "matched_same_specimen"
    found = reader.relationship(a, b)
    return found["matchedness"] if found else "unknown"


def family(reader, dataset: str) -> str:
    """The cohort family `dataset` belongs to: the smallest dataset id joined
    to it by same-specimen, serial-section or matched-patient relations."""
    parent: dict = {}

    def root(x):
        while parent.get(x, x) != x:
            x = parent[x]
        return x
    for rel in reader.relationships():
        if rel["matchedness"] in FAMILY:
            ra, rb = root(rel["a"]), root(rel["b"])
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
    return root(dataset)


def together(reader, datasets) -> dict:
    """`{dataset: key}` for those of `datasets` that hold some of the same people, one key to each such set. Their
    results are one group of evidence whatever the samples are called in each: two names for one patient are not two
    patients, and cohorts that share only some of them do not replicate each other."""
    datasets = sorted({str(d) for d in datasets if d})
    joined = {d: d for d in datasets}

    def root(x):
        while joined[x] != x:
            x = joined[x]
        return x
    families = {d: family(reader, d) for d in datasets} if len(datasets) > 1 else {}
    for i, a in enumerate(datasets):
        for b in datasets[i + 1:]:
            if families[a] == families[b] or matchedness(reader, a, b) == "partially_matched":
                ra, rb = root(a), root(b)
                joined[max(ra, rb)] = min(ra, rb)
    sets: dict = {}
    for d in datasets:
        sets.setdefault(root(d), []).append(d)
    return {d: digest({"same_people": held}, 8) for held in sets.values() if len(held) > 1 for d in held}


# -- the profile --------------------------------------------------------------------------------------


def _key(text) -> str:
    """A name as two datasets are compared on it: case, spaces and punctuation set aside."""
    return re.sub(r"[^0-9a-z+]", "", str(text).lower())


def _feature(name) -> str:
    """A feature's name without a mass-cytometry metal tag (`1021522Tm169Di EGFR`, `CD45(Sm152Di)`)."""
    bare = _key(_METAL.sub(" ", str(name)))
    return bare or _key(name)


def _idKey(text) -> str:
    """A sample id with case, separators and the leading zeros of its numbers set aside (`P-01` is `p1`)."""
    return re.sub(r"(?<!\d)0+(?=\d)", "", re.sub(r"[^0-9a-z]", "", str(text).lower()))


def _shape(text) -> str:
    """How an id is written: each letter by its case, each run of digits as one `0` (`P00_img1` is `A0_aaa0`)."""
    return re.sub(r"[A-Z]", "A", re.sub(r"[a-z]", "a", re.sub(r"\d+", "0", str(text))))[:40]


def _stem(name: str) -> str | None:
    """A file's name without its suffixes and the numbers or one-letter parts that end it (`cohort12_a.h5ad`
    is `cohort`), so two parts of one study share it."""
    text = str(name or "").split(".")[0].lower()
    while True:
        shorter = re.sub(r"(?:[-_ ]*\d+|[-_ ]+[a-z])$", "", text)
        if shorter == text or not shorter:
            break
        text = shorter
    return text or None


def featureProfile(names) -> dict:
    """A panel as similarity compares it: `{n, keys}` (every feature, compared exactly) up to `MAX_FEATURES`,
    else `{n, sketch}` (the `MAX_FEATURES` smallest hashes, a bottom-k sketch the overlap is estimated from)."""
    keys = sorted({_feature(n) for n in names if str(n).strip()} - {""})
    if len(keys) <= MAX_FEATURES:
        return {"n": len(keys), "keys": keys}
    return {"n": len(keys), "sketch": sorted(digest(k, 6) for k in keys)[:MAX_FEATURES]}


def profileOf(facts: dict) -> dict:
    """What `similarity` compares, bounded: the panel, the columns, the levels of up to 12 of them (40 each,
    never the sample's or the patient's: ids are compared apart), how the sample ids are written, the
    source's folder and stem, the resolution, platform and size, and the question's words."""
    sample, patient = facts.get("sample_column"), facts.get("patient_column")
    levels: dict = {}
    for column, values in (facts.get("levels") or {}).items():
        if column in (sample, patient) or len(levels) >= MAX_LEVEL_COLUMNS:
            continue
        kept = sorted({_key(v) for v in values or () if _LETTER.search(str(v))} - {""})[:MAX_LEVELS]
        if kept:
            levels[_key(column)] = kept
    ids = [str(s) for s in facts.get("sample_ids") or ()]
    shapes = Counter(_shape(s) for s in ids)
    source = str(facts.get("source") or "")
    path = PurePath(source) if source and ("/" in source or "\\" in source) else None
    features = facts.get("feature_profile") or featureProfile(facts.get("markers") or ())
    return {"features": features,
            "columns": sorted({_key(c) for c in facts.get("columns") or ()} - {""})[:MAX_COLUMNS],
            "levels": levels,
            "id_patterns": {p: round(n / len(ids), 3) for p, n in shapes.most_common(MAX_PATTERNS)} if ids else {},
            "source_dir": str(path.parent) if path else None, "stem": _stem(path.name) if path else None,
            "resolution": facts.get("resolution"), "platform": facts.get("platform"), "cells": facts.get("cells"),
            "n_samples": facts.get("n_samples"), "patient_column": patient,
            "question_tokens": sorted(set(facts.get("question_tokens") or ()))[:MAX_QUESTION]}


# -- similarity ---------------------------------------------------------------------------------------------


def _jaccard(a, b):
    a, b = set(a or ()), set(b or ())
    if not a or not b:
        return None, a, b
    return len(a & b) / len(a | b), a, b


def _featureOverlap(fa: dict, fb: dict):
    """`(value, detail, sketched)`: the share of the smaller panel's features the other measures too."""
    if not fa.get("n") or not fb.get("n"):
        return None, "a panel is not known", False
    smaller = min(fa["n"], fb["n"])
    if "keys" in fa and "keys" in fb:
        shared = sorted(set(fa["keys"]) & set(fb["keys"]))
        names = f": {', '.join(shared[:8])}{', ...' if len(shared) > 8 else ''}" if shared else ""
        return len(shared) / smaller, f"{len(shared)} of {smaller} features in both{names}", False
    sa = set(fa.get("sketch") or (digest(k, 6) for k in fa.get("keys") or ()))
    sb = set(fb.get("sketch") or (digest(k, 6) for k in fb.get("keys") or ()))
    k = min(len(sa), len(sb))
    if not k:
        return None, "a panel is not known", True
    lowest = sorted(sa | sb)[:k]
    jaccard = sum(1 for h in lowest if h in sa and h in sb) / k
    shared = jaccard * (fa["n"] + fb["n"]) / (1 + jaccard)
    return min(1.0, shared / smaller), f"about {round(shared)} of {smaller} features in both (estimated)", True


def _same(a, b, what):
    if a in (None, "", "unknown") or b in (None, "", "unknown"):
        return None, f"the {what} of one is not known"
    return (1.0, f"both {a}") if a == b else (0.0, f"{a} and {b}")


def similarity(a: dict, b: dict) -> dict:
    """How alike two cohorts are, from their rows (`register`'s, or the store's), and the relation the rules
    propose from it. Pure: every feature is recorded with its value (None when either profile lacks it),
    weight and detail; `basis` is always `proposed`, whatever the rules say."""
    a, b = sorted((a, b), key=lambda c: str(c["dataset"]))
    pa, pb = a.get("profile") or {}, b.get("profile") or {}
    features: dict = {}
    caveats: list = []

    def put(name, value, detail, weight=None):
        features[name] = {"value": None if value is None else round(float(value), 3),
                          "weight": WEIGHTS[name] if weight is None else weight, "detail": detail}

    put("same_modality", *_same(a.get("modality"), b.get("modality"), "modality"))
    put("same_resolution", *_same(pa.get("resolution"), pb.get("resolution"), "resolution"))
    put("same_platform", *_same(pa.get("platform"), pb.get("platform"), "platform"))
    fa, fb = pa.get("features") or {}, pb.get("features") or {}
    value, detail, sketched = _featureOverlap(fa, fb)
    weight = WEIGHTS["feature_overlap"]
    if value is not None and min(fa["n"], fb["n"]) <= SMALL_PANEL:
        weight /= 2
        caveats.append(f"a panel of {min(fa['n'], fb['n'])} features or fewer shares markers by chance: its "
                       "overlap counts half")
    if sketched and value is not None:
        caveats.append("the panels are too large to compare name by name: their overlap is estimated from a "
                       f"{MAX_FEATURES}-feature sketch")
    put("feature_overlap", value, detail, weight)
    value, ca, cb = _jaccard(pa.get("columns"), pb.get("columns"))
    put("column_overlap", value, "no columns known" if value is None else f"{len(ca & cb)} of {len(ca | cb)} "
                                                                           "column names in both")
    poolA = {v for values in (pa.get("levels") or {}).values() for v in values}
    poolB = {v for values in (pb.get("levels") or {}).values() for v in values}
    value, _, _ = _jaccard(poolA, poolB)
    shared = sorted(poolA & poolB)
    put("shared_levels", value, "no named levels known" if value is None else (
        f"{len(shared)} of {len(poolA | poolB)} levels in both" + (f": {', '.join(shared[:8])}" if shared else "")))
    ia, ib = pa.get("id_patterns") or {}, pb.get("id_patterns") or {}
    if ia and ib:
        common = sum(min(ia[p], ib[p]) for p in set(ia) & set(ib))
        put("sample_id_pattern", common, f"ids written as {', '.join(sorted(ia)[:3])} and {', '.join(sorted(ib)[:3])}")
    else:
        put("sample_id_pattern", None, "one has no sample ids")
    for name, field, what in (("same_source_dir", "source_dir", "folder"), ("same_stem", "stem", "file name")):
        x, y = pa.get(field), pb.get(field)
        if not x or not y:
            put(name, None, f"the {what} of one is not known")
        else:
            put(name, float(x == y), f"the same {what}" if x == y else f"different {what}s")
    value, qa, qb = _jaccard(pa.get("question_tokens"), pb.get("question_tokens"))
    put("question_overlap", value, "no question known" if value is None else f"{len(qa & qb)} of {len(qa | qb)} "
                                                                             "question words in both")
    na, nb = pa.get("cells"), pb.get("cells")
    put("cell_count_ratio", min(na, nb) / max(na, nb) if na and nb else None,
        f"{na} and {nb} cells" if na and nb else "a cell count is not known")
    idsA, idsB = set(a.get("sample_ids") or ()), set(b.get("sample_ids") or ())
    if idsA and idsB:
        literal = len(idsA & idsB) / min(len(idsA), len(idsB))
        keysA, keysB = {_idKey(s) for s in idsA}, {_idKey(s) for s in idsB}
        normalised = len(keysA & keysB) / min(len(keysA), len(keysB))
        put("shared_ids", literal, f"{len(idsA & idsB)} sample ids in both")
        put("normalised_shared_ids", normalised, f"{len(keysA & keysB)} in both once case, separators and leading "
                                                 "zeros are set aside")
    else:
        put("shared_ids", None, "one has no sample ids")
        put("normalised_shared_ids", None, "one has no sample ids")
    scored = [f for f in features.values() if f["weight"] > 0 and f["value"] is not None]
    total = sum(f["weight"] for f in scored)
    score = sum(f["weight"] * f["value"] for f in scored) / total if total else 0.0
    coverage = total / sum(w for w in WEIGHTS.values() if w > 0)
    proposed, rule = _rule(a, b, features, score, coverage)
    return {"a": a["dataset"], "b": b["dataset"], "basis": "proposed", "proposed": proposed, "rule": rule,
            "score": round(score, 3), "coverage": round(coverage, 3), "features": features, "caveats": caveats}


def _rule(a: dict, b: dict, features: dict, score: float, coverage: float) -> tuple:
    """`(proposed, rule)`: the first rule that holds, in order; `proposed` None when none does."""
    value = {name: f["value"] for name, f in features.items()}
    if a.get("identity_fp") and a.get("identity_fp") == b.get("identity_fp"):
        return None, "same_content"                     # inferred, never proposed
    literal = value["shared_ids"] or 0.0
    if (value["normalised_shared_ids"] or 0.0) >= NORMALISED_MATCHED and literal < SHARED_IDS_MATCHED:
        return "matched_patient", "normalised_ids"
    if literal > 0:
        return None, "shared_ids"                       # partially matched, inferred: nothing else is proposed
    if coverage < MIN_COVERAGE:
        return None, "too_little_to_compare"
    sameModality = value["same_modality"] == 1.0
    if sameModality and a.get("modality") in SECTIONED and value["same_source_dir"] == 1.0 \
            and (value["feature_overlap"] or 0.0) >= SERIAL_FEATURES \
            and (value["sample_id_pattern"] or 0.0) >= SERIAL_PATTERN:
        return "serial_section", "side_by_side"
    if sameModality and score >= SIMILAR_AT:
        return "similar_cohort", "similar"
    if score <= INDEPENDENT_AT:
        return "independent_cohort", "dissimilar"
    return None, "between"


# -- proposals ----------------------------------------------------------------------------------------------


def proposalId(found: dict) -> str:
    """The same pair and the same suggestion are one proposal, however often the profiles are compared."""
    return f"cp_{digest({'a': found['a'], 'b': found['b'], 'proposed': found['proposed']}, 5)}"


def _because(found: dict) -> list:
    """The details of the features that weighed most for what is proposed (for independence, against
    similarity), strongest first."""
    if found["proposed"] == "matched_patient":
        return [found["features"]["normalised_shared_ids"]["detail"]]
    against = found["proposed"] == "independent_cohort"
    ranked = sorted(((f["weight"] * (1 - f["value"] if against else f["value"]), name)
                     for name, f in found["features"].items() if f["value"] is not None and f["weight"] > 0),
                    reverse=True)
    return [found["features"][name]["detail"] for _, name in ranked[:3]]


def consultCard(proposal: dict) -> dict:
    """What the cohort consultation carries about a proposal: the datasets, why it is suggested, the option
    suggested and the proposal itself (scores, never a decision)."""
    kind = proposal["proposed"]
    because = _because(proposal)
    return {"datasets": [proposal["a"], proposal["b"]],
            "why": WHY[kind].format(score=f"{proposal['score']:.2f}", because="; ".join(because)),
            "suggested": SUGGESTED[kind], "suggested_matchedness": kind,
            "proposal": {"id": proposal["id"], "proposed": kind, "basis": "proposed", "score": proposal["score"],
                         "rule": proposal["rule"], "because": because,
                         "features": {n: f["value"] for n, f in proposal["features"].items()}}}


def _pairConsults(tx, a: str, b: str) -> list:
    subject = f"{a}|{b}"
    return [c for c in tx.consults(state="open") + tx.consults(state="pending")
            if c["trigger"] == "cohort_relationship" and c.get("subject_id") == subject]


def _supersede(tx, row: dict, *, why: str) -> None:
    tx.emit("cohort.proposal_decided", {"id": row["id"], "state": "superseded", "matchedness": None, "why": why,
                                        "by": SYSTEM})
    held = tx.consult(row["consult_id"]) if row.get("consult_id") else None
    if held is not None and held["state"] in ("open", "pending"):
        tx.emit("consult.dismissed", {"id": held["id"], "state": "dismissed"})


def propose(tx, mine: dict, other: dict) -> dict | None:
    """Compare two cohorts' profiles and record what they suggest: once per pair and suggestion, with one
    `cohort_relationship` consultation carrying it; a suggestion that no longer holds is superseded. The
    relationship is not touched. The new proposal, or None."""
    found = similarity(mine, other)
    a, b = found["a"], found["b"]
    pid = proposalId(found) if found["proposed"] else None
    for held in tx.cohortProposals(a, b, state="open"):
        if held["id"] != pid:
            _supersede(tx, held, why=found["rule"])
    if pid is None:
        return None
    existing = tx.cohortProposal(pid)
    if existing is not None and existing["state"] != "superseded":
        return None
    proposal = {"id": pid, **found}
    labels = {c["dataset"]: c.get("label") or c["dataset"] for c in (mine, other)}
    raised = _consult.raiseOne(tx, "cohort_relationship", subject_id=f"{a}|{b}", question_id=None,
                               salient=[a, b, pid], title=f"{labels[a]} and {labels[b]}",
                               extra=consultCard(proposal))
    for held in _pairConsults(tx, a, b):
        if raised is None or held["id"] != raised["id"]:
            # The question this one asked is asked again, with what the profiles suggest.
            tx.emit("consult.dismissed", {"id": held["id"], "state": "dismissed"})
    payload = {**proposal, "consult_id": raised["id"] if raised else None}
    tx.emit("cohort.proposed", payload)
    return payload


def openProposal(reader, a: str, b: str) -> dict | None:
    found = reader.cohortProposals(a, b, state="open")
    return found[-1] if found else None


def decideProposal(tx, a: str, b: str, matchedness: str, *, by: dict) -> dict:
    """A person says how two cohorts relate: the open proposal for the pair is accepted (the same relation)
    or rejected (another), the relation is declared with the proposal as its evidence, and the pair's
    consultation is answered. Without a proposal, a declaration as before. Only a person decides a proposal;
    `declare`'s own check stands."""
    proposal = openProposal(tx, a, b)
    person = (by or {}).get("kind") == "person"
    if proposal is not None and not person:
        raise PermissionError("only a person decides a relation proposed between two cohorts")
    evidence = {}
    if proposal is not None:
        accepted = matchedness == proposal["proposed"]
        tx.emit("cohort.proposal_decided", {"id": proposal["id"], "state": "accepted" if accepted else "rejected",
                                            "matchedness": matchedness, "by": by})
        held = proposalOf(proposal)
        evidence = {"proposal": {"id": held["id"], "proposed": held["proposed"], "score": held["score"],
                                 "rule": held["rule"], "accepted": accepted}}
    row = declare(tx, a, b, matchedness, by=by, evidence=evidence)
    if person:
        for held in _pairConsults(tx, *sorted((a, b))):
            tx.emit("consult.answered", {"id": held["id"], "state": "answered"})
    return row


def proposalOf(row: dict) -> dict:
    """A stored proposal in the shape `similarity` returns, with its id, state and consultation: what a
    page or a tool shows."""
    detail = row.get("detail") or {}
    return {"id": row["id"], "a": row["a"], "b": row["b"], "basis": "proposed", "proposed": row["proposed"],
            "rule": detail.get("rule"), "score": row["score"], "coverage": detail.get("coverage"),
            "features": row.get("features") or {}, "caveats": detail.get("caveats") or [], "state": row["state"],
            "consult_id": row.get("consult_id"), **({"decided": detail["decided"]} if detail.get("decided") else {})}
