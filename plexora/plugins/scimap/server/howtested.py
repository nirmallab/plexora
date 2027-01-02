"""How a step was tested, written by code: one record for each tested step, and one plain sentence made from it.

    of(body, effective, step)      the record of a step's summary, or None where the step tested nothing
                                   (`feature`: of that row of its table, where the step holds it, else of its
                                   leading row)
    said(record)                   its sentence
    for_cells(notebook_id, ids)    `{cell_id: record}` of the tested steps among `ids`
    test_words(name)               a test's name as the page says it ("mannwhitney": "Mann–Whitney test")

The record is read off what the step itself holds: the test and the p of its table's leading row, the unit and the
groups of its contract, the pairing and the adjustment of the call that ran. Nothing is asked of a model, so it costs
nothing and says the same on the step, under an answer that cites the step, and wherever else it is shown.

    {"step", "feature", "test_name", "test_words", "unit_words", "n", "groups": [{"name", "n"}], "paired_by",
     "adjusted_for", "p", "p_adjusted", "tests_in_family", "effect", "effect_words", "interval", "text"}

A step that describes (no p read, cells as the unit, too few samples) has no record: what was not tested is said by
the step's own headline. One exception: pairs of cell types set against chance inside each image, then tested across
the images or patients (Cell-cell interaction, Spatial distance). That test ran, so it has a record, with
`describes` true and the chance model in `against`; its sentence says it describes the images. On real tissue with no
relation between the types by construction it passed 99.5% of the time against shuffled labels (2027-01-01), so its p
is never evidence of attraction or avoidance.
"""

from __future__ import annotations

#: SCIMAP Pro's names of its tests, in words.
TESTS = {
    "mannwhitney": "Mann–Whitney test", "wilcoxon": "Wilcoxon signed-rank test", "signed-rank": "Wilcoxon signed-rank test",
    "exact": "Exact rank test", "pairedT": "Paired t-test",
    "oneSampleT": "One-sample t-test", "ttest": "t-test", "welch": "Welch t-test", "kruskal": "Kruskal–Wallis test",
    "anova": "ANOVA", "fisher": "Fisher exact test", "chi2": "Chi-squared test", "spearman": "Spearman rank correlation",
    "pearson": "Pearson correlation", "kendall": "Kendall rank correlation", "coxPH": "Cox regression",
    "logRank": "Log-rank test", "adjusted": "Linear model", "randomIntercept": "Mixed model",
    "varianceComponents": "Mixed model", "permutation": "Permutation test",
    "insufficient": "Too few samples", "constant": "Every value the same",
}
#: Names that say no test ran.
NOT_RUN = ("insufficient", "constant", "failed")
#: The test of a function whose table names none.
_BY_FUNCTION = {"cl.survivalAnalysis": "coxPH", "tl.mixedModel": "randomIntercept"}
#: The prefix Survival gives a column it adjusts for (tools.CLINICAL_ADJUST).
_ADJUST = "plexora_adjust_"
_NAMES = {words: name for name, words in reversed(list(TESTS.items()))}


def test_words(name) -> str:
    """A test's name in words; a name not known here is shown as it is."""
    name = str(name or "")
    return TESTS.get(name, name)


def _column(columns, keys, labels) -> int | None:
    for i, c in enumerate(columns):
        if str(c.get("key")) in keys or str(c.get("label") or "").strip().lower() in labels:
            return i
    return None


def _number(row, at):
    value = row[at] if at is not None and at < len(row) else None
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value else None


def _is(row, feature) -> bool:
    """Whether a table's row is the one named `feature`: by its first cell, or "CD8 T cell in Tumor" by its first
    cell and another."""
    name, _, inside = str(feature).partition(" in ")
    return bool(row) and (str(row[0]) == str(feature) or (bool(inside) and str(row[0]) == name and inside in map(str, row[1:])))


def of(body, effective=None, step=None, feature=None) -> dict | None:
    body = body if isinstance(body, dict) else {}
    contract = body.get("contract") if isinstance(body.get("contract"), dict) else {}
    unit = body.get("unit") if isinstance(body.get("unit"), dict) else {}
    table = body.get("table") if isinstance(body.get("table"), dict) else {}
    columns = [c for c in table.get("columns") or [] if isinstance(c, dict)]
    across = contract.get("across_images") if isinstance(contract.get("across_images"), dict) else {}
    if contract.get("chance_model") and across.get("tested"):
        return _against_chance(body, contract, across, step, feature)
    if contract.get("test") == "logRank" and contract.get("p") is not None and contract.get("p_read"):
        return _log_rank(contract, unit, step)
    if contract.get("tested") is False or contract.get("p_read") is False or unit.get("describes") or not columns:
        return None
    p_at, adj_at = _column(columns, ("p", "pval"), ("p",)), _column(columns, ("padj", "pval_adj"), ("adjusted p",))
    test_at = _column(columns, ("test",), ("test",))
    read = [r for r in table.get("rows") or [] if _number(r, p_at) is not None or _number(r, adj_at) is not None]
    mine = next((r for r in read if _is(r, feature)), None) if feature is not None else None
    lead = mine or next(iter(read), None)
    if lead is None:
        return None
    effective = effective if isinstance(effective, dict) else {}
    kwargs = effective.get("kwargs") if isinstance(effective.get("kwargs"), dict) else {}
    said = str(lead[test_at]) if test_at is not None and test_at < len(lead) and lead[test_at] else ""
    name = _NAMES.get(said, said) or _BY_FUNCTION.get(effective.get("key")) or None
    if name in NOT_RUN:
        return None
    effect_at = _column(columns, ("effect",), ()) or (1 if len(columns) > 1 and columns[1].get("num") else None)
    low, high = _number(lead, _column(columns, ("lo", "ci_low"), ("95% low",))), _number(lead, _column(columns, ("hi", "ci_high"), ("95% high",)))
    names, sizes = contract.get("groups") or [], contract.get("per_group") or []
    groups = [{"name": str(g), "n": int(n)} for g, n in zip(names, sizes)] if len(names) == len(sizes) else []
    if not groups:
        shown = (effective.get("display") or {}).get("groups")
        groups = [{"name": str(g), "n": int(n)} for g, n in shown.items()] if isinstance(shown, dict) else []
    adjusted = [str(c).removeprefix(_ADJUST) for c in kwargs.get("covariates") or []]
    family = contract.get("n_tests") or sum(1 for r in table.get("rows") or [] if _number(r, p_at) is not None)
    record = {
        "step": step, "feature": str(feature) if mine else str(lead[0]),
        "test_name": name, "test_words": test_words(name) if name else None,
        "unit_words": unit.get("unit") or contract.get("unit"), "n": unit.get("n") or contract.get("n"),
        "groups": groups, "paired_by": kwargs.get("pairBy") or None, "adjusted_for": adjusted,
        "p": _number(lead, p_at), "p_adjusted": _number(lead, adj_at), "tests_in_family": int(family) if family else None,
        "effect": _number(lead, effect_at), "effect_words": str(columns[effect_at].get("label")) if effect_at is not None else None,
        "interval": [low, high] if low is not None and high is not None else None,
    }
    record["text"] = said_of(record)
    return record


def _log_rank(contract, unit, step) -> dict:
    """The record of Survival by sample groups: one log-rank test, counted by permutation where a group is small
    (SCIMAP Pro's `pMethod`)."""
    words = TESTS["logRank"] + (", by permutation" if str(contract.get("p_method") or "").startswith("permutation") else "")
    groups = [{"name": str(g["group"]), "n": int(g["n"])} for g in contract.get("groups") or [] if isinstance(g, dict)]
    record = {
        "step": step, "feature": "Time to the event", "test_name": "logRank", "test_words": words,
        "unit_words": unit.get("unit") or contract.get("unit"), "n": contract.get("n") or unit.get("n"), "groups": groups,
        "paired_by": None, "adjusted_for": [], "p": contract["p"], "p_adjusted": None, "tests_in_family": 1,
        "effect": None, "effect_words": None, "interval": None, "p_method": contract.get("p_method"),
    }
    record["text"] = said_of(record)
    return record


def _against_chance(body, contract, across, step, feature) -> dict | None:
    """The record of pairs set against chance inside each image and tested across the images or patients."""
    from plexora.plugins.scimap.server import headlines

    seen = contract.get("chance_seen")
    if isinstance(seen, dict):
        # A zone, patches, hotspots that meet (`headlines.seen_against`): what was seen, against what, and no p.
        unit = across.get("unit") or "image"
        record = {"step": step, "feature": seen.get("feature"), "test_name": None, "test_words": None, "unit_words": unit,
                  "n": across.get("n"), "groups": [], "paired_by": None, "adjusted_for": [], "p": None, "p_adjusted": None,
                  "tests_in_family": None, "effect": None, "effect_words": None, "interval": None, "describes": True,
                  "chance_model": contract["chance_model"], "against": headlines.chance_words(contract["chance_model"]),
                  "seen": seen.get("seen"), "pairs_seen": None}
        record["text"] = said_of(record)
        return record
    near = isinstance(body.get("null"), list)
    counted = [q for q in (body.get("null") if near else body.get("pairs")) or []
               if isinstance(q, dict) and q.get("p") is not None and not q.get("floored")]
    pairs = [q for q in counted if not q.get("left_out")]

    def name(q):
        return f"{q.get('from')} to the nearest {q.get('to')}" if near else f"{q.get('from')} next to {q.get('to')}"
    mine = next((q for q in pairs if name(q) == str(feature)), None) if feature is not None else None
    named = contract.get("lead") or ()
    lead = mine or next((q for q in pairs if [q.get("from"), q.get("to")] == list(named)), None) \
        or max((q for q in pairs if q.get("log_ratio") is not None), key=lambda q: abs(q["log_ratio"]), default=None)
    if lead is None:
        return None
    n = lead.get("n_replicates") or across.get("n")
    unit = across.get("unit") or "image"
    test = _NAMES.get(str(across.get("test") or ""), str(across.get("test") or "").split(",")[0]) or None
    record = {
        "step": step, "feature": name(lead), "test_name": test, "test_words": test_words(test) if test else None,
        "unit_words": unit, "n": n, "groups": [],
        # No p: inside images it is below 0.05 for nearly every pair of real tissue, related or not. The step's table
        # keeps it; the record says what was seen.
        "paired_by": None, "adjusted_for": [], "p": None, "p_adjusted": None,
        "tests_in_family": len(pairs), "effect": lead.get("log_ratio"), "effect_words": "Times chance (log2)", "interval": None,
        "describes": True, "chance_model": contract["chance_model"], "against": headlines.chance_words(contract["chance_model"]),
        "seen": (f"{headlines.times(lead['log_ratio'])} {'the distance expected by chance' if near else 'chance'}"
                 if lead.get("log_ratio") is not None else None),
        # Counted as the step's own note counts them: a pair read in fewer images is still one of them.
        "pairs_seen": headlines.pairs_seen(counted, headlines.count(int(n), unit), contract["chance_model"], near=near) if n else None,
    }
    record["text"] = said_of(record)
    return record


def said_of(record) -> str:
    """"Mann–Whitney test over 16 images (8 non-responder, 8 responder). CD8 T cell: p 0.0002; 0.0011 after correcting
    for 7 tests." """
    from plexora.plugins.scimap.server import headlines

    n, unit = record.get("n"), str(record.get("unit_words") or "sample")
    over = f" over {headlines.count(int(n), unit)}" if n else ""
    groups = record.get("groups") or []
    if groups:
        over += " (" + ", ".join(f"{g['n']} {g['name']}" for g in groups) + ")"
    if record.get("paired_by"):
        over += f", each {record['paired_by']} compared with itself"
    if record.get("adjusted_for"):
        over += ", adjusted for " + headlines._and(record["adjusted_for"])  # noqa: SLF001
    p, adjusted, family = record.get("p"), record.get("p_adjusted"), record.get("tests_in_family") or 0
    told = f"p {headlines.p_text(p)}" if p is not None else ""
    if adjusted is not None:
        after = f"after correcting for {family} tests" if family > 1 else "after correction"
        told = f"{told}; {headlines.p_text(adjusted)} {after}" if told else f"p {headlines.p_text(adjusted)} {after}"
    if record.get("describes"):
        # Against chance inside each image: what ran, and that its p describes the images.
        from plexora.plugins.scimap.server.headlines import LABEL_SHUFFLE

        why = ", not attraction or avoidance" if record.get("chance_model") == LABEL_SHUFFLE else \
            ": the chance model is experimental" if record.get("chance_model") == "independentPatterns" else \
            ": a lead to test between groups of patients"
        seen = f" {record.get('feature')}: {record['seen']}." if record.get("seen") else ""
        counted = f" {record['pairs_seen']}" if record.get("pairs_seen") else ""
        return f"{record.get('against') or 'Against chance'} in each image.{seen}{counted} This describes the images{why}."
    return f"{record.get('test_words') or 'Tested'}{over}. {record.get('feature')}: {told}."


said = said_of


def for_cells(notebook_id, cell_ids) -> dict:
    """`{cell_id: record}` of the tested steps among `cell_ids`, in their order. A step that is gone, was not run, or
    tested nothing is left out."""
    from plexora.plugins.scimap.server import notebooks

    out = {}
    for cell_id in dict.fromkeys(cell_ids or ()):
        try:
            record = notebooks.summary(notebook_id, cell_id).get("how_tested")
        except Exception:  # noqa: BLE001 -- nothing to say of a step that cannot be read
            record = None
        if record:
            out[cell_id] = record
    return out
