"""One journal row as evidence: what it measured, on what, and what it says about a claim.

Pure: `journal.collect` reads the session and hands this module plain values.
A record keeps what the run recorded -- its function and evidence tier, the
unit of replication and the number of replicates, whether it is a cohort
result, its readouts (at most `MAX_READOUTS` rows of feature, effect,
interval and q, never the table) -- and two keys:

    analysisFingerprint   the function, the arguments that change what it
                          computes, the dataset and what its inputs were
                          produced by: the same analysis run again has the
                          same fingerprint, and is the same evidence
    independenceGroup     the cohort family and the individuals behind the
                          samples (images mapped to their patient when that is
                          known): two results on the same patients are one
                          group, however different their functions, units or
                          statistics -- a colocalisation and a co-occurrence
                          on one image are one observation of it, never two

A readout bears on a claim when its feature is the claim's subject (or
object); the link's role says how: `supports` (significant, in the claim's
direction), `challenges` (significant, the other way), `tests` (not
significant -- never a challenge on its own; a null is evidence against a
claim only through a bound set before the result, `bounds`).
"""

from __future__ import annotations

import math

from ._text import digest, words

#: Arguments that do not change what a run computes.
INCIDENTAL = frozenset({"label", "recompute", "verbose", "outputDir", "fileName", "show", "returnFig", "interactive",
                        "figsize", "dpi", "title", "nJobs", "n_jobs"})
EFFECT_COLUMNS = ("effect", "effectSize", "log2FoldChange", "log2FC", "logFC", "meanDiff", "difference",
                  "estimate", "coef", "zscore", "z", "score", "logRatio", "log2Ratio")
#: The two columns of a pair table: co-occurrence and composition (`phenotype`, `neighbour_phenotype`),
#: colocalisation (`typeA`, `typeB`).
PAIR_COLUMNS = (("phenotype", "neighbour_phenotype"), ("typeA", "typeB"))
Q_COLUMNS = ("pval_adj", "pvalAdj", "qval", "padj", "fdr", "qvalue")
P_COLUMNS = ("pval", "pvalue", "p_value", "p")
FEATURE_COLUMNS = ("feature", "index", "name", "marker", "phenotype", "gene", "domain", "pair")
CI_COLUMNS = (("ci_low", "ci_high"), ("ciLow", "ciHigh"), ("lower", "upper"))
GROUP_COLUMNS = ("group", "stratum", "comparison")
ALPHA = 0.05
MAX_READOUTS = 200
TIERS = ("descriptive", "within-image", "cohort")
ROLES = ("supports", "challenges", "tests", "contextual_support", "contextual_challenge")
NATIVE_ROLES = ("supports", "challenges", "tests")


def tierOf(value) -> tuple[str, list]:
    """A registry tier as one of `TIERS`, with a reason when it was not one."""
    if value in TIERS:
        return value, []
    if value == "per-image":
        return "within-image", ["tier_unknown"]
    return "descriptive", ["tier_unknown"]


#: The most individuals an evidence record names.
MAX_INDIVIDUALS = 2000


def arguments(row: dict) -> dict:
    return {k: v for k, v in sorted((row.get("arguments") or {}).items()) if k not in INCIDENTAL}


def analysisFingerprint(row: dict, *, datasetIdentity: str | None = None, stages=None) -> str:
    # A host that stamps content says what was read, not only who wrote it: the same content is the same input.
    inputs = sorted((i.get("key"), i.get("stamp") or i.get("producer")) for i in row.get("inputs") or ())
    return digest({"function": row.get("function"), "arguments": arguments(row),
                   "dataset": datasetIdentity or row.get("dataset"), "inputs": inputs, "stages": stages or None})


def independenceGroup(*, family: str, unit: str | None = None, sampleKeys) -> str:
    """The group a result's evidence counts in: its cohort family and the individuals it rests on. The unit is
    not part of it: one image tested twice, at the cell and at the edge, is one image."""
    return digest({"family": family, "samples": sorted({str(s) for s in sampleKeys or ()})}, 8)


def overlapping(records) -> dict:
    """`{evidence id: group}` for records whose individuals overlap within one cohort family.

    A result on a cohort and a result on the same cohort with one patient left out rest on the same people: they
    are one group of evidence, not a repeat. Records that share any individual (directly, or through a third) get
    one group, the smallest of theirs; a record that names no individuals keeps the group it has."""
    held = [(r["id"], (r.get("record") or {}).get("cohort_family") or (r.get("record") or {}).get("dataset_identity")
             or r.get("dataset") or "", set((r.get("record") or {}).get("individuals") or ()), r["independence_group"])
            for r in records]
    parent = {i: i for i, _f, who, _g in held if who}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen: dict = {}
    for i, family, who, _group in held:
        for person in who:
            first = seen.setdefault((family, person), i)
            if first != i:
                parent[find(i)] = find(first)
    groups: dict = {}
    for i, _family, who, group in held:
        if who:
            groups.setdefault(find(i), []).append(group)
    return {i: min(groups[find(i)]) for i, _family, who, _group in held if who}


def _first(columns, wanted):
    lowered = {str(c).lower(): c for c in columns}
    for name in wanted:
        if name.lower() in lowered:
            return lowered[name.lower()]
    return None


def _number(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(out) or math.isinf(out) else round(out, 6)


def _declared(frame, schema, limit) -> list:
    """Readouts from the columns a test contract declares (`_contracts.columnsFor`)."""
    columns = schema.get("columns") or {}
    names = list(frame.columns)
    feature = columns.get("feature")
    pair = feature if isinstance(feature, list) and set(feature) <= set(names) else None
    if feature == "_index" or (not pair and feature not in names):
        feature = names[0]
    effectName = columns.get("effect") if columns.get("effect") in names else None
    q = columns.get("q") if columns.get("q") in names else None
    p = columns.get("p") if columns.get("p") in names else None
    group = columns.get("group") if columns.get("group") in names else None
    scale = columns.get("scale") if columns.get("scale") in names else None
    image = columns.get("image") if columns.get("image") in names else None
    ci = columns.get("ci") if isinstance(columns.get("ci"), list) and set(columns["ci"]) <= set(names) else None
    n = columns.get("n") if columns.get("n") in names else None
    effect = schema.get("effect") or {}
    metricColumn = effect.get("metric_column") if effect.get("metric_column") in names else None
    if pair:
        a, b = pair
        frame = frame[frame[a].astype(str) != frame[b].astype(str)]
        if q is not None or effectName is not None:
            order = frame.assign(_q=frame[q] if q is not None else 0,
                                 _e=-frame[effectName].abs() if effectName is not None else 0)
            frame = order.sort_values(["_q", "_e"]).drop(columns=["_q", "_e"])
    out = []
    for _, row in frame.head(limit).iterrows():
        item = {"feature": f"{row[pair[0]]}|{row[pair[1]]}" if pair else str(row[feature]),
                "group": str(row[scale]) if scale is not None else (str(row[group]) if group is not None else None),
                "effect": _number(row[effectName]) if effectName is not None else None,
                "q": _number(row[q]) if q is not None else None, "p": _number(row[p]) if p is not None else None,
                "schema": "declared", "contract": schema.get("contract")}
        if pair:
            item["pair"] = [str(row[pair[0]]), str(row[pair[1]])]
        elif "::" in item["feature"]:
            # A per-sample statistic summarised across the cohort: `A::B` or `A::B::<scale>`.
            parts = item["feature"].split("::")
            if len(parts) in (2, 3):
                item["pair"] = parts[:2]
                item["feature"] = "|".join(parts[:2])
                if len(parts) == 3 and _number(parts[2]) is not None:
                    item["group"] = parts[2]
        if scale is not None:
            item["scale"] = _number(row[scale])
        if image is not None:
            item["sample"] = str(row[image])
        if ci:
            item["ci_low"], item["ci_high"] = _number(row[ci[0]]), _number(row[ci[1]])
        if n is not None:
            item["n"] = _number(row[n])
        if effectName is not None:
            item["effect_metric"] = str(row[metricColumn]) if metricColumn else str(effect.get("metric") or effectName)
        means = [c for c in names if str(c).startswith("mean_")]
        if means:
            item["means"] = {str(c)[5:]: _number(row[c]) for c in means}
        out.append(item)
    return out


def readouts(frame, *, limit: int = MAX_READOUTS, schema: dict | None = None) -> list:
    """`[{feature, group, effect, q, p, ci_low, ci_high, means}]` from a result
    table, at most `limit` rows; nothing else of the table is kept. With
    `schema` (a test contract's columns) the declared columns are read and each
    readout says so (`schema: declared`); without one the columns are guessed
    by name, and each readout says that too."""
    if frame is None or not hasattr(frame, "columns") or not len(frame):
        return []
    if schema:
        return _declared(frame, schema, limit)
    columns = list(frame.columns)
    feature = _first(columns, FEATURE_COLUMNS) or columns[0]
    effect = _first(columns, EFFECT_COLUMNS)
    q = _first(columns, Q_COLUMNS)
    p = _first(columns, P_COLUMNS)
    group = _first(columns, GROUP_COLUMNS)
    # A pair measured at several distances (colocalisation) says something different at each: keep the radius.
    if group is None and "radius" in columns:
        group = "radius"
    # A pair table (who sits next to whom) says something about two types at once: its readout is the pair,
    # and the strongest pairs are the ones kept when the table is longer than `limit`.
    paired = next(((a, b) for a, b in PAIR_COLUMNS if a in columns and b in columns), None)
    if paired:
        a, b = paired
        frame = frame[frame[a].astype(str) != frame[b].astype(str)]
        if q is not None or effect is not None:
            order = frame.assign(_q=frame[q] if q is not None else 0,
                                 _e=-frame[effect].abs() if effect is not None else 0)
            frame = order.sort_values(["_q", "_e"]).drop(columns=["_q", "_e"])
    ci = next(((lo, hi) for lo, hi in CI_COLUMNS if _first(columns, (lo,)) and _first(columns, (hi,))), None)
    means = [c for c in columns if str(c).startswith("mean_")]
    out = []
    for _, row in frame.head(limit).iterrows():
        name = f"{row[paired[0]]}|{row[paired[1]]}" if paired else str(row[feature])
        item = {"feature": name, "group": str(row[group]) if group is not None else None,
                "effect": _number(row[effect]) if effect is not None else None,
                "q": _number(row[q]) if q is not None else None, "p": _number(row[p]) if p is not None else None}
        if ci:
            item["ci_low"], item["ci_high"] = _number(row[_first(columns, (ci[0],))]), _number(
                row[_first(columns, (ci[1],))])
        if means:
            item["means"] = {str(c)[5:]: _number(row[c]) for c in means}
        if effect is not None:
            item["effect_metric"] = str(row.get("effectType") or effect) if hasattr(row, "get") else str(effect)
        if paired:
            item["pair"] = [str(row[paired[0]]), str(row[paired[1]])]
        item["schema"] = "guessed"
        out.append(item)
    return out


def hasStatistic(readoutRows) -> bool:
    return any(r.get("q") is not None or r.get("p") is not None for r in readoutRows or ())


def fromRow(row: dict, *, tier, evidence: dict | None, readoutRows: list, datasetIdentity: str | None = None,
            family: str | None = None, sampleKeys=(), stages=None, plan: dict | None = None,
            artifacts: list | None = None, modality: str = "unknown", measurement: str = "unknown",
            evidenceId: str | None = None) -> dict:
    """The evidence record for one journal row."""
    evidence = dict(evidence or {})
    tierName, reasons = tierOf(tier)
    unit = evidence.get("unitOfReplication") or None
    n = evidence.get("nReplicates") if evidence.get("nReplicates") is not None else evidence.get("nSamples")
    cohortReady = bool(evidence.get("cohortReady")) and tierName == "cohort"
    validity, detail = "valid", {"reasons": list(reasons)}
    if hasStatistic(readoutRows) and not unit:
        validity = "quarantined"
        detail["reasons"].append("unit_not_recorded")
    fingerprint = analysisFingerprint(row, datasetIdentity=datasetIdentity, stages=stages)
    group = independenceGroup(family=family or datasetIdentity or row.get("dataset") or "", unit=unit,
                              sampleKeys=sampleKeys)
    record = {"arguments": arguments(row), "inputs": row.get("inputs") or [], "outputs": row.get("outputs"),
              "evidence": evidence, "plan": plan or None, "figure": row.get("figure"), "artifacts": artifacts or [],
              "stages": stages or None, "warnings": list(row.get("warnings") or ())[:10],
              "modality": modality, "measurement": measurement, "dataset_identity": datasetIdentity,
              "cohort_family": family, "n_samples": evidence.get("nSamples"), "by": row.get("by"),
              # Who it rests on, kept so two results that share a patient are never read as a repeat (`overlapping`).
              "individuals": sorted({str(s) for s in sampleKeys or ()})[:MAX_INDIVIDUALS],
              "branch": row.get("branch"), "seconds": row.get("seconds"), "n": row.get("n"),
              # When the run started, by the host's clock: a test written down before it is its own test (`attempts`).
              "started_at": row.get("started_at"),
              "per_arm": evidence.get("nPerGroup"), "groups": evidence.get("groups"),
              "tier_reasons": reasons, "harness_version": None}
    return {"id": evidenceId or f"ev_{digest(row.get('execution_id'), 5)}", "execution_ref": row.get("execution_id"),
            "dataset": row.get("dataset"), "dataset_revision": row.get("dataset_revision_after"),
            "function": row.get("function"), "label": row.get("label"), "tier": tierName,
            "analysis_fp": fingerprint, "independence_group": group, "unit": unit,
            "n_replicates": int(n) if isinstance(n, (int, float)) else None, "cohort_ready": cohortReady,
            "record": record, "readouts": readoutRows[:MAX_READOUTS], "validity": validity,
            "validity_detail": detail}


# -- what a readout says about a claim ---------------------------------------------------------------


def _names(text) -> set:
    folded = " ".join(words(text))
    return {folded, folded.replace(" ", ""), folded.replace("+", "")} if folded else set()


def matches(feature: str, term: str, aliases=()) -> bool:
    if not term:
        return False
    wanted = _names(term)
    for alias in aliases or ():
        wanted |= _names(alias)
    return bool(_names(feature) & wanted)


def pick(readoutRows: list, claim: dict, aliases=(), *, scale=None) -> dict | None:
    """The readout row about the claim's subject (else its object), preferring
    the row over all groups. A pair measured at several distances is read at
    `scale` (the radius the hypothesis declared before its run) when one is
    given, else at the shortest, and the readout says which (`scale_basis`)."""
    pairs = [r for r in readoutRows or () if r.get("pair")]
    if pairs:
        # A pair speaks to a claim only when the claim names both of its types, in either order.
        subject, other = claim.get("subject"), claim.get("object")
        if not subject or not other:
            return None
        def named(also):
            return [row for row in pairs
                    if (matches(row["pair"][0], subject, also) and matches(row["pair"][1], other, also))
                    or (matches(row["pair"][0], other, also) and matches(row["pair"][1], subject, also))]
        # The names as written first: `aliases` are both ends' together, so B cells beside T cells would also
        # answer to T cells beside T cells.
        found = named(()) or [row for row in named(aliases) if row["pair"][0] != row["pair"][1]]
        if not found:
            return None
        radii = [_number(row.get("group")) for row in found]
        if all(r is not None for r in radii) and len(set(radii)) > 1:
            if scale is not None:
                # The scale declared before the run decides; every other radius is exploratory.
                chosen = min(set(radii), key=lambda r: abs(r - float(scale)))
                basis = "declared"
            else:
                # Undeclared: "next to" is the shortest one, since sharing a region is not contact.
                chosen, basis = min(radii), "scale_unspecified"
            found = [{**row, "scale_basis": basis} for row, r in zip(found, radii) if r == chosen]
        return found[0]
    for term in (claim.get("subject"), claim.get("object")):
        rows = [r for r in readoutRows or () if matches(r.get("feature"), term, aliases)]
        if rows:
            rows.sort(key=lambda r: (r.get("group") not in (None, "all", "None"), str(r.get("group"))))
            return rows[0]
    return None


def observedSign(readout: dict, claim: dict) -> int | None:
    """+1 / -1: which way the result went, in the claim's terms; None when it cannot tell.
    With a contrast (`scope.contrast = {higher, lower}` levels) the arms' means
    decide; otherwise the effect's sign."""
    contrast = (claim.get("scope") or {}).get("contrast") or {}
    means = readout.get("means") or {}
    high, low = contrast.get("higher"), contrast.get("lower")
    if high is not None and low is not None and str(high) in means and str(low) in means:
        a, b = means[str(high)], means[str(low)]
        if a is None or b is None or a == b:
            return None
        return 1 if a > b else -1
    effect = readout.get("effect")
    if effect is None or effect == 0:
        return None
    return 1 if effect > 0 else -1


def role(readout: dict, claim: dict) -> tuple[str, list]:
    """`(role, reasons)` of one readout for one claim."""
    q = readout.get("q") if readout.get("q") is not None else readout.get("p")
    if q is None and claim.get("relation") != "descriptive" and claim.get("direction") in ("up", "down"):
        # A fraction or a distance with no null behind it says which way, never whether: context only.
        return "contextual_support", ["no_statistic"]
    if claim.get("relation") == "descriptive" or q is None:
        return "supports", ["descriptive_readout"] if q is None else []
    if q > ALPHA:
        return "tests", ["not_significant"]
    direction = claim.get("direction")
    if direction == "none":
        return "challenges", ["effect_where_none_claimed"]
    sign = observedSign(readout, claim)
    if direction not in ("up", "down") or sign is None:
        return "supports", ["direction_not_checked"]
    wanted = 1 if direction == "up" else -1
    reasons = [] if (claim.get("scope") or {}).get("contrast") else ["direction_from_effect_sign"]
    return ("supports" if sign == wanted else "challenges"), reasons
