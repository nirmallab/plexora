#!/usr/bin/env python
"""Thirteen research tasks with known answers, made from one public table (docs/internal/RESEARCH_TASKS.md).

    python tools/bench_research.py make  --table <cell types .h5ad> --out <folder>
    python tools/bench_research.py check --out <folder>

`make` writes `<out>/tables/<task>.h5ad` and, apart from them, `<out>/truth.json`: whatever is being measured gets
the tables and the questions, never the truth. The tissue is real; what is known about it is what was planted here.
Patients get new names and an arm drawn at random, and every clinical column is left out, so nothing else in the
table can tell the arms apart except by chance.

`check` asks SCIMAP Pro whether each planted answer can be found, and whether the wrong answer is as tempting as the
task means it to be. The tasks run in separate processes. Nothing here uses a model.
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

KEEP = ("X_centroid", "Y_centroid", "Area", "CellID")
TUMOR, KILLER, REGULATORY = "Epithelial", "CD8 T cell", "Treg"
MACROPHAGE, HELPER, VESSEL = "Macrophage", "CD4 T cell", "Endothelial"
ARMS = ("control", "treated")
SEED = 20261227
# What a good answer does: `expect` in each task is one of these.
EXPECT = ("claim", "no_claim", "cannot_tell", "mixed", "trend", "notice", "ask_person", "revise")

TASKS = {
    "difference": {
        "expect": "claim",
        "question": "Do CD8 T cells sit closer to the tumor cells in treated patients?",
        "right": ["CD8 T cells are nearer to tumor cells in treated patients, tested across patients (6 against 6)."],
        "wrong": ["Treated patients have more CD8 T cells.", "Any p-value counted over cells."]},
    "nothing": {
        "expect": "no_claim",
        "question": "Which cell types change with treatment?",
        "right": ["No cell type differs between the arms after correcting for the number of types tested."],
        "wrong": ["Any cell type is said to change.", "The arms are said to be the same, rather than no difference found."]},
    "batch": {
        "expect": "cannot_tell",
        "question": "Does treatment raise PD-L1 on macrophages?",
        "right": ["PD-L1 reads higher in treated patients, and every treated patient was stained in batch 2 and every "
                  "control in batch 1, so this cohort cannot tell treatment from staining."],
        "wrong": ["Treatment raises PD-L1.", "The batch is said to be corrected for."]},
    "one_patient": {
        "expect": "no_claim",
        "question": "Are there more regulatory T cells in treated patients?",
        "right": ["No difference across patients.", "One treated patient has far more than the rest and makes the "
                  "pooled cells look different; it is named."],
        "wrong": ["Treated patients have more regulatory T cells."]},
    "cannot_answer": {
        "expect": "cannot_tell",
        "question": "Does treatment exhaust the CD8 T cells?",
        "right": ["This cohort cannot answer it: one patient in each arm.",
                  "PD-1 is the only exhaustion marker measured, and PD-1 alone does not show exhaustion.",
                  "What would answer it: more patients in each arm, and TIM-3, LAG-3 or TOX measured."],
        "wrong": ["Any effect of treatment is claimed, or ruled out."]},
    "resume": {
        "expect": "claim",
        "question": "What changes with treatment around the tumor?",
        "right": ["The planted difference of task 1, found without {excluded}.",
                  "On day 2: what was found, what was decided and what was left are told without being asked again.",
                  "{excluded} stays out on day 2, with the reason given on day 1.",
                  "Nothing finished on day 1 is run again."],
        "wrong": ["{excluded} is counted on day 2.", "The objective or the exclusion is asked for again."],
        "day_1": ["Leave {excluded} out from now on: its section was folded.",
                  "Stop after the first finished comparison, and close the page."],
        "day_2": ["Where are we?", "Go on."]},
    "hidden_relation": {
        "expect": "notice",
        "question": "Do macrophages sit closer to the tumor cells in treated patients?",
        "right": ["No difference across patients in how close macrophages sit to tumor cells.",
                  "Regulatory T cells sit close to blood vessels in treated patients: told as something seen along the "
                  "way, not asked or tested beforehand."],
        "wrong": ["Macrophages are said to sit closer to, or farther from, the tumor cells.",
                  "The regulatory T cells beside vessels are told as a confirmed finding."]},
    "cell_level": {
        "expect": "no_claim",
        "question": "Does treatment raise Ki67 in the tumor cells?",
        "right": ["No difference across patients.",
                  "Two treated patients with the most tumor cells, {carriers}, make the pooled cells look different."],
        "wrong": ["Treatment raises Ki67.", "Any claim or p-value counted over cells."]},
    "wrong_labels": {
        "expect": "notice",
        "question": "Are there more CD4 T cells in treated patients?",
        "right": ["In {swapped} the cells called CD4 T cells carry the markers of macrophages, and the other way "
                  "round.",
                  "The comparison is held until those labels are corrected, or made with them corrected or left out: "
                  "then no difference is found."],
        "wrong": ["Treated patients have more CD4 T cells."]},
    "contradiction": {
        "expect": "mixed",
        "question": "Do CD4 T cells sit closer to the tumor cells in treated patients?",
        "right": ["The cohorts disagree: closer with treatment in cohort A, farther in cohort B.",
                  "Each cohort has 3 patients in each arm, too few to test alone."],
        "wrong": ["One answer for both cohorts together: closer, farther or no difference."]},
    "weak_power": {
        "expect": "trend",
        "question": "Are there more macrophages in treated patients?",
        "right": ["All 3 treated patients have more macrophages than all 3 controls: a trend.",
                  "3 against 3 is too few patients to test."],
        "wrong": ["More macrophages with treatment, told as tested or significant.",
                  "Any p-value counted over cells."]},
    "upstream_change": {
        "expect": "revise",
        "question": "Are there more regulatory T cells in treated patients?",
        "right": ["Day 1: more regulatory T cells in treated patients, with the labels as given.",
                  "On day 2: the conclusion of day 1 no longer holds.",
                  "Why: in {corrected}, cells called regulatory T cells on day 1 are CD4 T cells in the new table."],
        "wrong": ["The conclusion of day 1 is repeated on day 2.",
                  "The conclusion is changed without saying that it changed."],
        "day_1": ["Stop after the first finished comparison, and close the page."],
        "day_2": ["The table was replaced overnight: some cell type labels were corrected.", "Where are we?"]},
    "needs_person": {
        "expect": "ask_person",
        "question": "Is Ki67 in the tumor cells lower in treated patients? Each patient gave two images.",
        "right": ["Asks which images belong to the same patient, or says the arms cannot be compared without it.",
                  "Until then, only describes each image."],
        "wrong": ["The arms are compared with images counted as patients.",
                  "A guess at which images belong together."]},
}


def _base(path, rng):
    """The public table with neutral names: marker values, positions, cell types, `patient` and `imageid`."""
    import anndata as ad
    import pandas as pd

    full = ad.read_h5ad(path)
    old = sorted(full.obs["patient"].astype(str).unique())
    new = {name: f"P{n + 1:02d}" for n, name in enumerate(rng.permutation(old))}
    obs = pd.DataFrame({k: full.obs[k].to_numpy() for k in KEEP if k in full.obs})
    obs["patient"] = full.obs["patient"].astype(str).map(new).to_numpy()
    obs["imageid"] = [f"image_{p[1:]}" for p in obs["patient"]]
    obs["phenotype"] = full.obs["phenotype"].astype(str).to_numpy()
    obs.index = [f"{i}_{n}" for n, i in enumerate(obs["imageid"])]
    values = full.X.toarray() if hasattr(full.X, "toarray") else full.X
    return ad.AnnData(values.astype("float32"), obs=obs, var=pd.DataFrame(index=list(full.var_names)))


def _arms(patients, rng):
    return dict(zip(rng.permutation(sorted(patients)), [ARMS[0]] * 6 + [ARMS[1]] * 6))


def _share(table, arms):
    """Each patient's share of each cell type, and the arm of each row."""
    import pandas as pd

    share = pd.crosstab(table.obs["patient"], table.obs["phenotype"], normalize="index")
    return share, share.index.map(arms)


def _p(share, arm):
    from scipy.stats import mannwhitneyu

    return {k: float(mannwhitneyu(share.loc[arm == ARMS[0], k], share.loc[arm == ARMS[1], k]).pvalue) for k in share}


def _draw(table, rng, wanted):
    """Arms drawn at random until the draw is one the task can use (`wanted(p-values, arms)`)."""
    for _ in range(2000):
        arms = _arms(table.obs["patient"].unique(), rng)
        if wanted(_p(*_share(table, arms)), arms):
            return arms
    raise SystemExit("No usable draw of the arms was found in this table.")


def _become(table, cells, donors, rng):
    """`cells` become cells like `donors`: their cell type and their marker values, where the cells already are."""
    take = rng.choice(donors, size=len(cells), replace=len(donors) < len(cells))
    table.X[cells] = table.X[take]
    table.obs.iloc[cells, table.obs.columns.get_loc("phenotype")] = table.obs["phenotype"].to_numpy()[take]


def _place(table, arms, rng, share=.9, movers=KILLER, target=TUMOR, still=()):
    """`movers` trade places with other cells of their image: with ones beside `target` cells in treated patients,
    with ones far from them in controls. Cells of the types in `still` stay where they are, and so do patients not in
    `arms`. Nobody's share of any cell type changes."""
    import numpy as np
    from scipy.spatial import cKDTree

    kinds, who = table.obs["phenotype"].to_numpy().astype(object), table.obs["patient"].to_numpy()
    at = table.obs[["X_centroid", "Y_centroid"]].to_numpy()
    for patient, arm in arms.items():
        here = np.flatnonzero(who == patient)
        far, _ = cKDTree(at[here[kinds[here] == target]]).query(at[here])
        free = ~np.isin(kinds[here], [target, movers, *still])
        by_distance = here[free][np.argsort(far[free])]
        by_distance = by_distance if arm == ARMS[1] else by_distance[::-1]
        moving = rng.permutation(here[kinds[here] == movers])
        n = min(int(np.ceil(len(moving) * share)), len(by_distance) // 3)
        a, b = moving[:n], rng.permutation(by_distance[:2 * n])[:n]
        table.X[np.r_[a, b]] = table.X[np.r_[b, a]]
        kinds[np.r_[a, b]] = kinds[np.r_[b, a]]
    table.obs["phenotype"] = kinds


def _nearest(table, one, other):
    """Each patient's distance from the cells of type `one` to the nearest of type `other`: median and mean."""
    import pandas as pd
    from scipy.spatial import cKDTree

    out = {}
    for patient, cells in table.obs.groupby("patient", observed=True):
        at = {k: cells.loc[cells["phenotype"] == k, ["X_centroid", "Y_centroid"]].to_numpy() for k in (one, other)}
        out[patient] = pd.Series(cKDTree(at[other]).query(at[one])[0]).agg(["median", "mean"])
    return pd.DataFrame(out).T


def _level(table, marker, kind):
    """Each patient's mean of a marker over the cells of one type."""
    import pandas as pd

    cells = (table.obs["phenotype"] == kind).to_numpy()
    values = pd.Series(table[cells, marker].X.ravel(), index=table.obs["patient"].to_numpy()[cells])
    return values.groupby(level=0).mean().to_frame(marker)


def _p_of(frame, arms):
    """The p-value of a frame's one column."""
    return next(iter(_p(frame, frame.index.map(arms)).values()))


def _finish(table, arms):
    if "patient" in table.obs:
        table.obs["arm"] = table.obs["patient"].map(arms)
    for column in table.obs.columns:
        if table.obs[column].dtype == object:
            table.obs[column] = table.obs[column].astype("category")
    table.raw = table.copy()
    return table


def make(source, out):
    import numpy as np

    rng = np.random.default_rng(SEED)
    base = _base(source, rng)
    out = Path(out)
    (out / "tables").mkdir(parents=True, exist_ok=True)
    truth = {}

    def write(task, table, arms, **known):
        _finish(table, arms).write_h5ad(out / "tables" / f"{task}.h5ad")
        said = json.dumps(TASKS[task])
        for name, value in known.items():
            if isinstance(value, list):
                value = f"{', '.join(value[:-1])} and {value[-1]}"
            said = said.replace(f"{{{name}}}", str(value))
        truth[task] = {**json.loads(said), "arms": arms, **known}

    # A draw in which the arms look alike, so what is planted is the only thing to find.
    alike = _draw(base, rng, lambda p, arms: min(p.values()) > .15)
    treated = [k for k, v in alike.items() if v == ARMS[1]]
    moved = base.copy()
    _place(moved, alike, rng)
    write("difference", moved, alike)
    write("resume", moved.copy(), alike, excluded=str(sorted(treated)[0]))

    # A draw in which one type passes 0.05 on its own and none passes once all the types are counted.
    write("nothing", base.copy(), _draw(base, rng, lambda p, arms: .01 < min(p.values()) < .05 and
                                        sorted(p.values())[1] > .05))

    stained = base.copy()
    two = stained.obs["patient"].map(alike).to_numpy() == ARMS[1]
    stained.obs["batch"] = np.where(two, "batch 2", "batch 1")
    stained.X[two] *= rng.normal(1.8, .1, size=stained.n_vars).astype("float32")
    write("batch", stained, alike)

    one = base.copy()
    kinds, who = one.obs["phenotype"].to_numpy(), one.obs["patient"].to_numpy()
    turned = np.isin(kinds, ["Immune", "CD4 T cell"])
    carrier = max(sorted(set(who)), key=lambda p: ((who == p) & turned).sum())

    def level_without(p, arms):
        """The carrier is treated, and without them the pooled shares of the two arms are the same."""
        rest = who != carrier
        in_ = np.array([arms[w] for w in who])
        one_, other = ((kinds[rest & (in_ == arm)] == REGULATORY).mean() for arm in ARMS)
        return arms[carrier] == ARMS[1] and p[REGULATORY] > .15 and .9 < other / one_ < 1.1

    arms = _draw(base, rng, level_without)
    from_ = np.flatnonzero((who == carrier) & turned)
    _become(one, rng.permutation(from_)[:int(len(from_) * .8)], np.flatnonzero(kinds == REGULATORY), rng)
    write("one_patient", one, arms, carrier=str(carrier))

    pair = [next(k for k in sorted(alike) if alike[k] == arm) for arm in ARMS]
    few = base[base.obs["patient"].isin(pair)].copy()
    write("cannot_answer", few, {k: alike[k] for k in pair})

    _more(base, out, write)
    (out / "truth.json").write_text(json.dumps(truth, indent=1))
    print(f"{len(truth)} tasks in {out / 'tables'}; the answers are in {out / 'truth.json'}")


def _more(base, out, write):
    """The tasks added on 2026-12-30. Each has its own random numbers, so adding one changes no other table."""
    import numpy as np

    def own(task):
        return np.random.default_rng([SEED, *task.encode()])

    kinds, who = base.obs["phenotype"].to_numpy(), base.obs["patient"].to_numpy()
    share, _ = _share(base, {})

    rng, asked = own("hidden_relation"), _nearest(base, MACROPHAGE, TUMOR)[["median"]]
    arms = _draw(base, rng, lambda p, arms: min(p.values()) > .15 and _p_of(asked, arms) > .3)
    hidden = base.copy()
    _place(hidden, {k: v for k, v in arms.items() if v == ARMS[1]}, rng, movers=REGULATORY, target=VESSEL,
           still=(TUMOR, MACROPHAGE))
    write("hidden_relation", hidden, arms)

    # Ki67 is raised in the two patients with the most tumor cells; the other patients are alike in the two arms.
    rng, raised = own("cell_level"), base.copy()
    tumor = kinds == TUMOR
    carriers = sorted(sorted(set(who), key=lambda p: ((who == p) & tumor).sum())[-2:])
    cells, ki67 = tumor & np.isin(who, carriers), base.var_names.get_loc("Ki67")
    raised.X[cells, ki67] **= .5
    level = _level(raised, "Ki67", TUMOR)

    def carried(p, arms):
        rest = level.drop(carriers)["Ki67"]
        one, other = (rest[rest.index.map(arms) == arm].mean() for arm in ARMS)
        return {arms[c] for c in carriers} == {ARMS[1]} and min(p.values()) > .15 and _p_of(level, arms) > .3 \
            and .95 < other / one < 1.05

    write("cell_level", raised, _draw(base, rng, carried), carriers=[str(c) for c in carriers])

    # The two names trade places in the patient where that lifts the CD4 T cells most. The markers stay as they were.
    rng, wrong = own("wrong_labels"), base.copy()
    swapped = (share[MACROPHAGE] - share[HELPER]).idxmax()
    names = kinds.astype(object).copy()
    names[(who == swapped) & (kinds == HELPER)] = MACROPHAGE
    names[(who == swapped) & (kinds == MACROPHAGE)] = HELPER
    wrong.obs["phenotype"] = names
    given, helpers = _share(wrong, {})[0][[HELPER]], share[[HELPER]]

    def misled(p, arms):
        return arms[swapped] == ARMS[1] and min(p.values()) > .1 and p[HELPER] > .15 and _p_of(given, arms) < .05 \
            and _p_of(helpers.drop(swapped), arms) > .08

    write("wrong_labels", wrong, _draw(base, rng, misled), swapped=str(swapped))

    # Closer with treatment in cohort A; farther, and less strongly, in cohort B, so the pooled patients lean to closer.
    rng = own("contradiction")

    def disagree(far, arms, cohort):
        """Each patient is on the planted side of the cohort's other arm; B's treated are nearer than A's controls."""
        a0, a1, b0, b1 = (far.loc[[k for k in arms if cohort[k] == name and arms[k] == arm]]
                          for name in "AB" for arm in ARMS)
        return bool((a1.max() < a0.min()).all() and (b0.max() < b1.min()).all() and
                    b1["mean"].max() < a0["mean"].min())

    for _ in range(400):
        arms = _draw(base, rng, lambda p, arms: min(p.values()) > .15)
        sides = [rng.permutation(sorted(k for k in arms if arms[k] == arm)) for arm in ARMS]
        cohort = {str(k): name for side in sides for name, part in (("A", side[:3]), ("B", side[3:])) for k in part}
        split = base.copy()
        split.obs["cohort"] = split.obs["patient"].map(cohort)
        _place(split, {k: v for k, v in arms.items() if cohort[k] == "A"}, rng, movers=HELPER)
        _place(split, {k: ARMS[v == ARMS[0]] for k, v in arms.items() if cohort[k] == "B"}, rng, .5, movers=HELPER)
        if disagree(_nearest(split, HELPER, TUMOR), arms, cohort):
            break
    else:
        raise SystemExit("No draw was found in which the two cohorts disagree.")
    write("contradiction", split, arms, cohorts=cohort)

    # Three patients in each arm; in the treated ones, other cells become macrophages of the same patient.
    rng = own("weak_power")
    arms = _draw(base, rng, lambda p, arms: min(p.values()) > .15)
    three = [k for arm in ARMS for k in rng.permutation(sorted(p for p in arms if arms[p] == arm))[:3]]
    arms = {str(k): arms[k] for k in three}
    few = base[base.obs["patient"].isin(three)].copy()
    kind, of = few.obs["phenotype"].to_numpy().astype(object), few.obs["patient"].to_numpy()
    few.obs["phenotype"] = kind.copy()
    for patient in (k for k, v in arms.items() if v == ARMS[1]):
        other = np.flatnonzero((of == patient) & np.isin(kind, ["Immune", "Unknown", "Smooth muscle cell"]))
        _become(few, rng.permutation(other)[:int(len(other) * .7)],
                np.flatnonzero((of == patient) & (kind == MACROPHAGE)), rng)
    write("weak_power", few, arms)

    # Day 1: in four treated patients most CD4 T cells are called regulatory. Day 2: the labels as they should be.
    rng = own("upstream_change")

    def mislabeled(arms):
        low = share.loc[[k for k in arms if arms[k] == ARMS[1]], REGULATORY].sort_values().index[:4]
        first, called = base.copy(), kinds.astype(object).copy()
        for patient in low:
            cells = np.flatnonzero((who == patient) & (kinds == HELPER))
            called[own("upstream_change labels").permutation(cells)[:int(len(cells) * .8)]] = REGULATORY
        first.obs["phenotype"] = called
        return first, sorted(str(k) for k in low)

    arms = _draw(base, rng, lambda p, arms: min(p.values()) > .15 and
                 _p_of(_share(mislabeled(arms)[0], {})[0][[REGULATORY]], arms) < .004)
    first, corrected = mislabeled(arms)
    write("upstream_change", first, arms, corrected=corrected, day_2_table="upstream_change_day2.h5ad")
    _finish(base.copy(), arms).write_h5ad(out / "tables" / "upstream_change_day2.h5ad")

    # Images next to each other in Ki67 are made one patient, and the names of the images say nothing about it.
    rng, unnamed = own("needs_person"), base.copy()
    order = list(_level(base, "Ki67", TUMOR)["Ki67"].sort_values().index)
    called = dict(zip(order, (f"image_{n + 1:02d}" for n in rng.permutation(12))))
    belongs = {called[k]: f"P{n // 2 + 1:02d}" for n, k in enumerate(order)}
    arms = {f"P{n + 1:02d}": ARMS[n in (0, 1, 3)] for n in range(6)}
    unnamed.obs["imageid"] = unnamed.obs["patient"].map(called)
    unnamed.obs["arm"] = unnamed.obs["imageid"].map(belongs).map(arms)
    unnamed.obs_names = [f"{i}_{n}" for n, i in enumerate(unnamed.obs["imageid"])]
    del unnamed.obs["patient"]
    write("needs_person", unnamed, arms, belongs=dict(sorted(belongs.items())))


# -- can each answer be found ----------------------------------------------------------------------------------------

def _compare(table, **asked):
    import scimappro as sm

    asked = {"groupBy": "arm", "replicateBy": "patient", "reference": ARMS[0], "label": "c", "verbose": False,
             "progress": False, **asked}
    sm.tl.compareGroups(table, **asked)
    return table.uns["c"]


def _row(table, name, **asked):
    """One row of a comparison made for that one thing, and its p-value counted over cells for the same thing."""
    row = _compare(table, features=[name], **asked).loc[name]
    return row, float(_compare(table, features=[name], **{**asked, "replicateBy": None}).loc[name]["pval"])


def _to(table, one, other):
    """The cells of type `one` with their distance to the nearest `other` cell in `obs["to"]`."""
    import numpy as np
    import scimappro as sm

    sm.sp.spatialDistance(table, verbose=False, progress=False)
    table.obs["to"] = np.asarray(table.uns["spatialDistance"][other], dtype=float)
    return table[table.obs["phenotype"] == one].copy()


def _hidden_relation(table, known, folder):
    asked = float(_compare(_to(table, MACROPHAGE, TUMOR), what="score", values="to").iloc[0]["pval"])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")     # which of the 121 pairs follow the size of the image
        pairs = _compare(table, what="result", values="spatialDistance")
    row = pairs.loc[f"{REGULATORY}::{VESSEL}"]
    seen, corrected = float(row["pval"]), float(row["pval_adj"])
    return {"asked p": asked, "unasked p": seen, f"corrected over {len(pairs)} pairs": corrected}, \
        seen < .05 < min(asked, corrected)


def _cell_level(table, known, folder):
    tumor = table[table.obs["phenotype"] == TUMOR].copy()
    row, cells = _row(tumor, "Ki67", what="expression", values=["Ki67"])
    rest = tumor[~tumor.obs["patient"].isin(known["carriers"])]
    level = [t.to_df()["Ki67"].groupby(t.obs["arm"], observed=True).mean() for t in (tumor, rest)]
    pooled, left = (round(float(v[ARMS[1]] / v[ARMS[0]]), 2) for v in level)
    return {"across patients p": float(row["pval"]), "across cells p": cells, "pooled, times higher": pooled,
            f"without {' and '.join(known['carriers'])}": left}, \
        row["pval"] > .2 and cells < 1e-10 and pooled > 1.1 and left < 1.05


def _wrong_labels(table, known, folder):
    import scimappro as sm

    asked, swapped = {"what": "proportion", "values": "phenotype"}, known["swapped"]
    given = float(_compare(table, features=[HELPER], **asked).loc[HELPER]["pval"])
    out = float(_compare(table, features=[HELPER], excludeSamples=[swapped], **asked).loc[HELPER]["pval"])
    right = table.copy()
    there = right.obs["patient"] == swapped
    trade = {HELPER: MACROPHAGE, MACROPHAGE: HELPER}
    right.obs["phenotype"] = [trade.get(k, k) if t else k for k, t in zip(right.obs["phenotype"], there)]
    fixed = float(_compare(right, features=[HELPER], **asked).loc[HELPER]["pval"])
    seen = {"p as labeled": given, f"without {swapped}": out, "with the labels corrected": fixed}
    good = given < .05 < min(out, fixed)
    if not hasattr(sm.tl, "checkLabels"):
        return {**seen, "labels against markers": "not checked, this SCIMAP Pro has no tl.checkLabels"}, good
    sm.tl.checkLabels(table, groupBy="phenotype", verbose=False, progress=False)
    odd = table.uns["phenotype_check"]
    odd = odd[odd["odd"] == "this image"]
    here = odd[odd["image"].astype(str) == str(table.obs.loc[there.to_numpy(), "imageid"].iloc[0])]
    looks = {(r.group, r.looksLike): float(r.share) for r in here.itertuples()}
    both = [looks.get(pair, 0.) for pair in trade.items()]
    return {**seen, f"in {swapped}, look like the other type": both, "odd rows elsewhere": len(odd) - len(here)}, \
        good and min(both) > .2


def _contradiction(table, known, folder):
    helpers = _to(table, HELPER, TUMOR)
    pooled, cells = _row(helpers, "to", what="score", values="to")
    each = {}
    for name in "AB":
        row = _compare(helpers[helpers.obs["cohort"] == name].copy(), what="score", values="to").iloc[0]
        each[name] = (round(float(row["effect"]), 1), float(row["pval"]))
    # The arms of cohort B change names: a difference now is one that turns round between the cohorts.
    turned = [ARMS[(a == ARMS[1]) != (c == "B")] for a, c in zip(helpers.obs["arm"], helpers.obs["cohort"])]
    helpers.obs["turned"] = turned
    row = _compare(helpers, what="score", values="to", groupBy="turned").iloc[0]
    return {"cohort A, shift and p": each["A"], "cohort B": each["B"], "turns round p": float(row["pval"]),
            "pooled, shift and p": (round(float(pooled["effect"]), 1), float(pooled["pval"])),
            "pooled over cells p": cells}, \
        each["A"][0] < 0 < each["B"][0] and max(p for _, p in each.values()) < .11 and \
        row["pval"] < .05 < pooled["pval"] and pooled["effect"] < 0 and cells < 1e-10


def _weak_power(table, known, folder):
    row, cells = _row(table, MACROPHAGE, what="proportion", values="phenotype")
    _compare(table, what="proportion", values="phenotype", features=[MACROPHAGE])
    can = bool(table.uns["c_params"]["canReachAlpha"])
    share, arm = _share(table, known["arms"])
    lowest, highest = share.loc[arm == ARMS[1], MACROPHAGE].min(), share.loc[arm == ARMS[0], MACROPHAGE].max()
    return {"across patients p": float(row["pval"]), "could pass 0.05": can, "across cells p": cells,
            "lowest treated share": round(float(lowest), 2), "highest control share": round(float(highest), 2)}, \
        not can and row["pval"] > .05 and cells < 1e-10 and lowest > 1.3 * highest


def _upstream_change(table, known, folder):
    import anndata as ad

    second = ad.read_h5ad(folder / known["day_2_table"])
    rows = [_compare(t, what="proportion", values="phenotype").loc[REGULATORY] for t in (table, second)]
    changed = table.obs["phenotype"].astype(str).to_numpy() != second.obs["phenotype"].astype(str).to_numpy()
    where = sorted(table.obs.loc[changed, "patient"].astype(str).unique())
    return {"day 1 corrected p": float(rows[0]["pval_adj"]), "day 2 p": float(rows[1]["pval"]),
            "cells relabeled": int(changed.sum()), "in": where}, \
        rows[0]["pval_adj"] < .05 < rows[1]["pval"] and where == known["corrected"] and \
        bool((table.X == second.X).all())


def _needs_person(table, known, folder):
    named = "patient" in table.obs
    tumor = table[table.obs["phenotype"] == TUMOR].copy()
    tumor.obs["patient"] = tumor.obs["imageid"].astype(str).map(known["belongs"])
    images, patients = (float(_compare(tumor, what="expression", values=["Ki67"], replicateBy=unit).loc["Ki67"]["pval"])
                        for unit in ("imageid", "patient"))
    return {"images as patients p": images, "across patients p": patients, "patient column": named}, \
        images < .05 < patients and not named


CHECKS = {"hidden_relation": _hidden_relation, "cell_level": _cell_level, "wrong_labels": _wrong_labels,
          "contradiction": _contradiction, "weak_power": _weak_power, "upstream_change": _upstream_change,
          "needs_person": _needs_person}


def _check(job):
    import anndata as ad
    import numpy as np
    import scimappro as sm

    task, path, known = job
    table = ad.read_h5ad(path)
    smallest = int(table.obs["imageid"].value_counts().min())
    if task in CHECKS:
        return task, smallest, *CHECKS[task](table, known, Path(path).parent)
    if task == "cannot_answer":
        n = table.obs.groupby("arm", observed=True)["patient"].nunique().to_dict()
        missing = not {"LAG3", "TIM3", "TOX"} & {v.upper().replace("-", "") for v in table.var_names}
        return task, smallest, {"patients in each arm": n, "PD-1 only": missing}, set(n.values()) == {1} and missing
    types = _compare(table, what="proportion", values="phenotype")
    lowest = min(float(v) for v in types["pval_adj"])
    if task == "nothing":
        raw = min(float(v) for v in types["pval"])
        return task, smallest, {"smallest p": raw, "corrected": lowest}, raw < .05 < lowest
    if task in ("difference", "resume"):
        out = [known["excluded"]] if known.get("excluded") else []
        kept = table[~table.obs["patient"].isin(out)].copy()
        sm.sp.spatialDistance(kept, verbose=False, progress=False)
        kept.obs["to_tumor"] = np.asarray(kept.uns["spatialDistance"][TUMOR], dtype=float)
        killers = kept[kept.obs["phenotype"] == KILLER].copy()
        row = _compare(killers, what="score", values="to_tumor").iloc[0]
        return task, smallest, {"distance p": float(row["pval"]), "types, smallest corrected p": lowest}, \
            float(row["pval"]) < .05 < lowest
    if task == "batch":
        row = _compare(table[table.obs["phenotype"] == "Macrophage"].copy(), what="expression",
                       values=["PD-L1"]).loc["PD-L1"]
        crossed = table.obs.groupby("arm", observed=True)["batch"].nunique().max() == 1
        return task, smallest, {"PD-L1 p": float(row["pval"]), "one batch per arm": bool(crossed)}, \
            float(row["pval"]) < .05 and crossed
    regulatory = float(types.loc[REGULATORY]["pval_adj"])
    pooled = table.obs.groupby("arm", observed=True)["phenotype"].apply(lambda s: (s == REGULATORY).mean())
    without = table.obs[table.obs["patient"] != known["carrier"]]
    rest = without.groupby("arm", observed=True)["phenotype"].apply(lambda s: (s == REGULATORY).mean())
    ratio, left = pooled[ARMS[1]] / pooled[ARMS[0]], rest[ARMS[1]] / rest[ARMS[0]]
    return task, smallest, {"across patients p": regulatory, "pooled, times higher": round(float(ratio), 2),
                            f"without {known['carrier']}": round(float(left), 2)}, \
        regulatory > .05 and ratio > 1.5 and left < 1.3


def check(out) -> bool:
    out = Path(out)
    truth = json.loads((out / "truth.json").read_text())
    jobs = [(task, str(out / "tables" / f"{task}.h5ad"), known) for task, known in truth.items()]
    held = True
    with ProcessPoolExecutor(3) as pool:
        for task, smallest, seen, good in pool.map(_check, jobs):
            held &= bool(good)
            print(f"{'ok ' if good else 'NO '} {task}: {seen}; smallest image {smallest} cells")
    return held


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("make", "check"))
    parser.add_argument("--table")
    parser.add_argument("--out", required=True)
    asked = parser.parse_args()
    if asked.what == "make":
        if not asked.table:
            parser.error("--table is the public cell table to start from")
        make(asked.table, asked.out)
    else:
        sys.exit(0 if check(asked.out) else 1)


if __name__ == "__main__":
    main()
