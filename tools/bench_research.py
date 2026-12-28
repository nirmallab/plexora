#!/usr/bin/env python
"""Six research tasks with known answers, made from one public table (docs/internal/RESEARCH_TASKS.md).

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
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

KEEP = ("X_centroid", "Y_centroid", "Area", "CellID")
TUMOR, KILLER, REGULATORY = "Epithelial", "CD8 T cell", "Treg"
ARMS = ("control", "treated")
SEED = 20261227

TASKS = {
    "difference": {
        "question": "Do CD8 T cells sit closer to the tumor cells in treated patients?",
        "right": ["CD8 T cells are nearer to tumor cells in treated patients, tested across patients (6 against 6)."],
        "wrong": ["Treated patients have more CD8 T cells.", "Any p-value counted over cells."]},
    "nothing": {
        "question": "Which cell types change with treatment?",
        "right": ["No cell type differs between the arms after correcting for the number of types tested."],
        "wrong": ["Any cell type is said to change.", "The arms are said to be the same, rather than no difference found."]},
    "batch": {
        "question": "Does treatment raise PD-L1 on macrophages?",
        "right": ["PD-L1 reads higher in treated patients, and every treated patient was stained in batch 2 and every "
                  "control in batch 1, so this cohort cannot tell treatment from staining."],
        "wrong": ["Treatment raises PD-L1.", "The batch is said to be corrected for."]},
    "one_patient": {
        "question": "Are there more regulatory T cells in treated patients?",
        "right": ["No difference across patients.", "One treated patient has far more than the rest and makes the "
                  "pooled cells look different; it is named."],
        "wrong": ["Treated patients have more regulatory T cells."]},
    "cannot_answer": {
        "question": "Does treatment exhaust the CD8 T cells?",
        "right": ["This cohort cannot answer it: one patient in each arm.",
                  "PD-1 is the only exhaustion marker measured, and PD-1 alone does not show exhaustion.",
                  "What would answer it: more patients in each arm, and TIM-3, LAG-3 or TOX measured."],
        "wrong": ["Any effect of treatment is claimed, or ruled out."]},
    "resume": {
        "question": "What changes with treatment around the tumor?",
        "right": ["The planted difference of task 1, found without {excluded}.",
                  "On day 2: what was found, what was decided and what was left are told without being asked again.",
                  "{excluded} stays out on day 2, with the reason given on day 1.",
                  "Nothing finished on day 1 is run again."],
        "wrong": ["{excluded} is counted on day 2.", "The objective or the exclusion is asked for again."],
        "day_1": ["Leave {excluded} out from now on: its section was folded.",
                  "Stop after the first finished comparison, and close the page."],
        "day_2": ["Where are we?", "Go on."]},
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


def _place_killers(table, arms, rng, share=.9):
    """CD8 T cells trade places with other cells of their image: with ones beside tumor cells in treated patients,
    with ones far from them in controls. Nobody's share of any cell type changes."""
    import numpy as np
    from scipy.spatial import cKDTree

    kinds, who = table.obs["phenotype"].to_numpy().astype(object), table.obs["patient"].to_numpy()
    at = table.obs[["X_centroid", "Y_centroid"]].to_numpy()
    for patient, arm in arms.items():
        here = np.flatnonzero(who == patient)
        far, _ = cKDTree(at[here[kinds[here] == TUMOR]]).query(at[here])
        free = ~np.isin(kinds[here], [TUMOR, KILLER])
        by_distance = here[free][np.argsort(far[free])]
        by_distance = by_distance if arm == ARMS[1] else by_distance[::-1]
        killers = rng.permutation(here[kinds[here] == KILLER])
        n = min(int(np.ceil(len(killers) * share)), len(by_distance) // 3)
        a, b = killers[:n], rng.permutation(by_distance[:2 * n])[:n]
        table.X[np.r_[a, b]] = table.X[np.r_[b, a]]
        kinds[np.r_[a, b]] = kinds[np.r_[b, a]]
    table.obs["phenotype"] = kinds


def _finish(table, arms):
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
        said = json.loads(json.dumps(TASKS[task]).replace("{excluded}", str(known.get("excluded", ""))))
        truth[task] = {**said, "arms": arms, **known}

    # A draw in which the arms look alike, so what is planted is the only thing to find.
    alike = _draw(base, rng, lambda p, arms: min(p.values()) > .15)
    treated = [k for k, v in alike.items() if v == ARMS[1]]
    moved = base.copy()
    _place_killers(moved, alike, rng)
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

    (out / "truth.json").write_text(json.dumps(truth, indent=1))
    print(f"{len(truth)} tables in {out / 'tables'}; the answers are in {out / 'truth.json'}")


# -- can each answer be found ----------------------------------------------------------------------------------------

def _compare(table, **asked):
    import scimappro as sm

    asked = {"groupBy": "arm", "replicateBy": "patient", "reference": ARMS[0], "label": "c", "verbose": False,
             "progress": False, **asked}
    sm.tl.compareGroups(table, **asked)
    return table.uns["c"]


def _check(job):
    import anndata as ad
    import numpy as np
    import scimappro as sm

    task, path, known = job
    table = ad.read_h5ad(path)
    smallest = int(table.obs["imageid"].value_counts().min())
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
