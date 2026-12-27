"""One picker for a group's top markers (WP30; INTERPRETATION-02, INTERPRETATION-R5-13).

Name groups' marker chips and the D4 "top N of each group" of a heatmap or dot plot read the same rule, from
SCIMAP Pro's per-group numbers (`pl.dotplot(returnData=True)`: each group's mean and the share of its cells
expressing each feature):

- the effect: the fold of the group's mean over the mean of the other groups, at least `MIN_FOLD` (positive:
  higher in this group). On logged values the fold is read from the difference of the means. Ranked by it. A
  z-score across the groups is not an effect: when nothing differs, noise is half a deviation from the mean too
  (INTERPRETATION-02: Poisson noise genes filled the second and third chips);
- the prevalence floor: at least `PREVALENCE` of the group's cells express it, so a feature seen in one or two
  cells of a group never leads it (a one-count control probe, a 2-count gene);
- never a nuclear stain or a control probe (WP29's rule: `tools.is_stain`, `tools.controls_in_matrix`).

Fewer than asked pass for a group: it gets fewer, and `note` says so ("only 2 markers set this group apart").
"""

from __future__ import annotations

#: The fold over the other groups a top marker reaches at least: half again as high.
MIN_FOLD = 1.5
#: The share of a group's cells that express a top marker at least.
PREVALENCE = 0.1


def excluded(names, work) -> set:
    """The features never ranked: nuclear stains (imaging, whole names) and control probes still analysed as
    genes."""
    from plexora.plugins.scimap.server import tools

    if not work:
        return set()  # a view's features are already without them (`views._view_markers`)
    controls = set(tools.controls_in_matrix(work)) if work else set()
    return {str(n) for n in names if tools.is_stain(n, work) or str(n) in controls}


def folds(means, logged=False):
    """Each group's mean over the mean of the other groups' means, as a log fold (natural log). On logged
    values (log1p), or on values that go below zero, the difference of the means stands for the log fold."""
    import numpy as np

    k = len(means.index)
    total = means.sum(axis=0)
    rest = (total - means) / max(1, k - 1) if k > 1 else means * 0.0
    if logged or bool((means.to_numpy(float) < 0).any()):
        return means - rest
    tiny = max(1e-12, float(np.nanmax(np.abs(means.to_numpy(float)))) * 1e-9) if means.size else 1e-12
    return np.log((means + tiny) / (rest + tiny))


def pick(frame, n=3, work=None, order=None, logged=False) -> dict:
    """`{group: [feature, ...]}`: each group's top `n` features by the rule above, best first. `frame` is
    SCIMAP Pro's dot plot table (columns group, marker, mean, fraction); `logged` when its means are of
    log1p values."""
    import math

    means = frame.pivot_table(index="group", columns="marker", values="mean", aggfunc="first")
    means.index = [str(i) for i in means.index]
    means.columns = [str(c) for c in means.columns]
    if "fraction" in frame.columns:
        share = frame.pivot_table(index="group", columns="marker", values="fraction", aggfunc="first")
        share.index = [str(i) for i in share.index]
        share.columns = [str(c) for c in share.columns]
        share = share.reindex(index=means.index, columns=means.columns).fillna(0.0)
    else:
        share = None
    drop = excluded(means.columns, work)
    effect = folds(means.fillna(0.0), logged)
    floor = math.log(MIN_FOLD)
    groups = [g for g in (order or []) if g in effect.index] or list(effect.index)
    out = {}
    for g in groups:
        row = effect.loc[g].sort_values(ascending=False, kind="stable")
        kept = []
        for marker, value in row.items():
            if len(kept) >= n or not value >= floor:
                break
            if marker in drop or (share is not None and float(share.at[g, marker]) < PREVALENCE):
                continue
            kept.append(str(marker))
        out[str(g)] = kept
    return out


def leaders(frame, work) -> dict:
    """`{group: feature}`: each group's first marker in a ranking of SCIMAP Pro (`sc.rankFeatures`) by the rule of
    Find markers: never a stain or a control probe, higher in the group, and in enough of its cells."""
    by, floor = ("auroc", 0.5) if "auroc" in frame.columns and frame["auroc"].notna().any() else ("score", 0.0)
    kept = frame[(frame[by].astype(float) > floor) & ~frame["feature"].astype(str).isin(
        excluded(set(frame["feature"].astype(str)), work))]
    if "pctGroup" in kept.columns:
        kept = kept[kept["pctGroup"].fillna(0.0).astype(float) >= PREVALENCE]
    first = kept.sort_values(by, ascending=False, kind="stable").drop_duplicates("group")
    return {str(g): str(f) for g, f in zip(first["group"], first["feature"])}


def note(found, n=3, word="markers") -> str | None:
    """What a group's list says when fewer than `n` features passed."""
    k = len(found or ())
    if k >= n:
        return None
    # The rule in the words, not "sets this group apart": a cluster named Endothelial from CD31 read "No marker
    # sets this group apart" beside its name, where CD31 was higher there, only not 1.5 times.
    one = word[:-1] if word.endswith("s") else word
    if k == 0:
        return f"No {one} is {MIN_FOLD:g} times higher here than in the other groups"
    return f"Only {k} {word if k != 1 else one} {'is' if k == 1 else 'are'} {MIN_FOLD:g} times higher here than in " \
           "the other groups"
