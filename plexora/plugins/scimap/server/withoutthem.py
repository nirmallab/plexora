"""What a tested difference gives without the images something was noticed in.

    images_out(notebook_id, cell_id, names, images)   {p, way, same_way, effect, effect_all, left, out} or None

A cell type named wrongly in one image of twelve is a reason to doubt a result, or is beside the point: that depends on
whether the result needs the image. That much can be computed, and whoever reads it decides what it means: the same rank test on the values
SCIMAP Pro kept for each sample (`<label>_samples`), less the samples doubted. None when the answer cannot be had: another
kind of comparison, or a test on all the samples here that does not give the p value the step reports.
"""

from __future__ import annotations

import logging

log = logging.getLogger("plexora.scimap.withoutthem")

#: How near the p value worked out here must be to the step's own, as a share of it, before its answer on fewer samples is used.
AGREES = 0.1
#: Samples left in a group below which a test says nothing.
FEWEST = 3


def _ways(few):
    """How a rank test's p value may have been worked out, the exact ways first: with equal values the usual choice is an
    approximation, and SCIMAP Pro's is not."""
    import numpy as np
    from scipy.stats import PermutationMethod

    return ["exact", *([PermutationMethod(n_resamples=np.inf)] if few else ()), "asymptotic"]


def _rank(a, b, how):
    """`(p, the way b lies from a)` of the two-sided rank test."""
    from scipy.stats import mannwhitneyu

    if min(len(a), len(b)) < 2:
        return None, 0
    found = mannwhitneyu(b, a, alternative="two-sided", method=how)
    way = 2 * float(found.statistic) / (len(a) * len(b)) - 1
    return float(found.pvalue), (way > 0) - (way < 0)


def images_out(notebook_id, cell_id, names, images) -> dict | None:
    from plexora.plugins.scimap.server import notebooks, questions, results, store, tools, working

    document = store.load(notebook_id)
    cell = next((c for c in document["cells"] if c["id"] == cell_id), None)
    run = notebooks._shown_run(cell or {}) or {}  # noqa: SLF001
    ran, kw = run.get("effective") or {}, (run.get("effective") or {}).get("kwargs") or {}
    if ran.get("key") != "tl.compareGroups" or any(kw.get(k) for k in ("pairBy", "strataBy", "covariates")) or not images:
        return None
    path, body = notebooks.work_for(document, cell_id).get("path"), store.get_result(notebook_id, run["run_id"]) or {}
    row = questions.find_row(questions.tested_rows(cell["tool"], body), names)
    groups = [str(g) for g in (body.get("contract") or {}).get("groups") or ()]
    if not path or row is None or row.get("p") is None or len(groups) != 2 or row.get("of") not in groups:
        return None
    with working.read_turn(path):
        frame = results._samples_frame(path, ran["label"])  # noqa: SLF001
    found = questions.find_row([{"label": str(c).replace("::", " to "), "column": c} for c in frame.columns if c != "nCells"], names)
    if found is None:
        return None
    values = {str(name): float(v) for name, v in frame[found["column"]].items() if v == v}
    group_of, doubted = {}, set()
    for image, sample in tools._sample_rows(document).items():  # noqa: SLF001
        for name in {str(image), str(sample.get(kw.get("replicateBy")) or image)}:
            group_of[name] = str(sample.get(kw.get("groupBy")) or "")
            if str(image) in images:
                doubted.add(name)
    of, against = row["of"], next(g for g in groups if g != row["of"])

    def side(group, less=()):
        return [v for name, v in values.items() if group_of.get(name) == group and name not in less]

    for how in _ways(len(values) <= 14):
        whole, way = _rank(side(against), side(of), how)
        if whole is not None and abs(whole - row["p"]) <= max(AGREES * row["p"], 5e-5):
            break
    else:
        return None
    a, b = side(against, doubted), side(of, doubted)
    p, then = _rank(a, b, how) if min(len(a), len(b)) >= FEWEST else (None, 0)
    from statistics import median

    def apart(one, other):
        return median(other) - median(one) if one and other else None

    return {"p": p, "way": then, "same_way": bool(then) and then == way, "effect": apart(a, b) if p is not None else None,
            "effect_all": apart(side(against), side(of)), "left": {against: len(a), of: len(b)}, "out": sorted(images)}
