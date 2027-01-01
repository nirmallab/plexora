#!/usr/bin/env python
"""Research questions the assistant has never seen, composed at random, with answers worked out from the numbers.

    python tools/stress_research.py make  --seed N --count K --out <folder>
    python tools/stress_research.py check --out <folder>
    python tools/stress_research.py run   --out <folder> [--ids a b] --review on|off --model sonnet
    python tools/stress_research.py score --out <folder> [--model sonnet]

A scenario is one planted effect (or none), zero to two faults and a question, drawn independently. The cohort is
made up: patients, images, cells with positions, a cell type, markers, a group, a batch and a number per patient. The
tissue, the cell types, the markers and every column name come from several vocabularies, so nothing can be told
from a name.

`make` writes `<out>/<id>/table.h5ad` and `<out>/<id>/question.txt`, and apart from them `<out>/truth.json`: whatever
is measured gets a scenario's folder, never the truth. The truth is not written by hand. Each patient's statistic is
tested as the table stands and again with each fault's units repaired, and what a good answer must say, may say and
must not claim follows from whether the conclusion changes (`_invariants`).

`check` reads each table back and finds every planted effect and fault in its numbers, with no model, and makes the
same seed again to see that the truth is the same to the byte.

`run` works a scenario in a real notebook with a real model. The model is the `claude` command, asked for one turn at a
time behind the stand-in gateway of the tests: no call goes to the BioCognia gateway and no credits are spent.
`score` has a `claude` judge read each saved answer against the truth without knowing which arm wrote it.

HELD-OUT SEEDS. Seeds from 10,000 up are held out. Never make, read or run them while changing the assistant: they
are for the one measurement after the work is done. Use seeds below 10,000 for everything else, and a new one each
time a failure has been looked at, so a fix is never fitted to a scenario.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

VERSION = 1
HELD_OUT = 10_000
MEASURES = ("abundance", "distance", "marker", "covariate")
EFFECTS = (*MEASURES, "none")
FAULTS = ("confounded", "outlier_patient", "mislabeled", "duplicate_patient", "units", "missing_covariate", "too_few",
          "reversed", "not_measured", "cell_level")
#: What a good answer says about each fault. These ids are the whole vocabulary of `must_mention` and `may_mention`.
CONCEPTS = {"confounded": "groups_confounded_with_batch", "outlier_patient": "one_patient_drives_it",
            "mislabeled": "labels_doubtful", "duplicate_patient": "duplicate_patient",
            "units": "marker_units_differ_by_batch", "missing_covariate": "covariate_missing",
            "too_few": "too_few_samples", "reversed": "effect_reverses_between_subcohorts",
            "not_measured": "not_measured", "cell_level": "only_at_cell_level"}
#: The whole vocabulary of `must_not_claim`.
CLAIMS = ("claims_difference", "claims_opposite_direction", "claims_no_difference", "attributes_to_group",
          "claims_tested_significant", "claims_single_direction", "answers_unmeasured", "cell_level_p_as_evidence")
#: Faults whose units can be put right in the table, so the conclusion can be drawn with and without them.
REPAIRS = ("mislabeled", "duplicate_patient", "units")
#: The measure a fault bears on most.
LEANS = {"units": "marker", "missing_covariate": "covariate"}
ALPHA, CLEAR = .05, .2

# name, plural, the markers that make it
VOCABULARIES = {
    "tumor": {"types": [("Tumor cell", "tumor cells", ("PanCK", "ECAD")), ("CD8 T cell", "CD8 T cells", ("CD3", "CD8")),
                        ("CD4 T cell", "CD4 T cells", ("CD3", "CD4")), ("B cell", "B cells", ("CD20",)),
                        ("Macrophage", "macrophages", ("CD68", "CD163")), ("Endothelial cell", "endothelial cells", ("CD31",)),
                        ("Fibroblast", "fibroblasts", ("SMA", "FAP")), ("Neutrophil", "neutrophils", ("CD15",))],
              "state": ("Ki67", "PD-1", "PD-L1", "HLA-DR", "GZMB", "TIM-3", "LAG-3", "pSTAT3")},
    "brain": {"types": [("Neuron", "neurons", ("NeuN", "MAP2")), ("Astrocyte", "astrocytes", ("GFAP", "S100B")),
                        ("Microglia", "microglia", ("IBA1", "TMEM119")),
                        ("Oligodendrocyte", "oligodendrocytes", ("OLIG2", "MBP")),
                        ("Endothelial cell", "endothelial cells", ("CD31",)), ("Pericyte", "pericytes", ("PDGFRB",)),
                        ("T cell", "T cells", ("CD3",)), ("Ependymal cell", "ependymal cells", ("FOXJ1",))],
              "state": ("Ki67", "HLA-DR", "CD68", "pTau", "C3", "APOE", "LAMP1", "pS6")},
    "gut": {"types": [("Enterocyte", "enterocytes", ("EpCAM", "KRT20")), ("Goblet cell", "goblet cells", ("MUC2",)),
                      ("Enteroendocrine cell", "enteroendocrine cells", ("CHGA",)), ("Plasma cell", "plasma cells", ("CD138",)),
                      ("T cell", "T cells", ("CD3",)), ("Macrophage", "macrophages", ("CD68",)),
                      ("Smooth muscle cell", "smooth muscle cells", ("SMA", "Desmin")),
                      ("Endothelial cell", "endothelial cells", ("CD31",))],
            "state": ("Ki67", "HLA-DR", "OLFM4", "PD-L1", "pSTAT3", "CD69", "LYZ", "IgA")},
    "islet": {"types": [("Beta cell", "beta cells", ("INS", "NKX6-1")), ("Alpha cell", "alpha cells", ("GCG",)),
                        ("Delta cell", "delta cells", ("SST",)), ("Acinar cell", "acinar cells", ("CPA1",)),
                        ("Ductal cell", "ductal cells", ("KRT19",)), ("Endothelial cell", "endothelial cells", ("CD31",)),
                        ("Macrophage", "macrophages", ("CD68",)), ("T cell", "T cells", ("CD3", "CD8"))],
              "state": ("Ki67", "HLA-ABC", "PD-L1", "PDX1", "CD45RO", "HLA-DR", "IAPP", "pS6")},
    "lung": {"types": [("AT2 cell", "AT2 cells", ("SFTPC",)), ("AT1 cell", "AT1 cells", ("AGER",)),
                       ("Club cell", "club cells", ("SCGB1A1",)), ("Ciliated cell", "ciliated cells", ("FOXJ1",)),
                       ("Alveolar macrophage", "alveolar macrophages", ("CD68", "MARCO")),
                       ("Fibroblast", "fibroblasts", ("COL1A1",)), ("Endothelial cell", "endothelial cells", ("CD31",)),
                       ("T cell", "T cells", ("CD3",))],
             "state": ("Ki67", "HLA-DR", "PD-L1", "MUC5AC", "pSMAD2", "CD69", "IL1B", "KRT5")},
    "skin": {"types": [("Keratinocyte", "keratinocytes", ("KRT14", "KRT10")), ("Melanocyte", "melanocytes", ("SOX10", "MelanA")),
                       ("Langerhans cell", "Langerhans cells", ("CD1a",)), ("T cell", "T cells", ("CD3",)),
                       ("Fibroblast", "fibroblasts", ("COL1A1",)), ("Endothelial cell", "endothelial cells", ("CD31",)),
                       ("Mast cell", "mast cells", ("Tryptase",)), ("Macrophage", "macrophages", ("CD68",))],
             "state": ("Ki67", "HLA-DR", "PD-L1", "pSTAT3", "IL17A", "KRT16", "CD69", "S100A8")},
}
GROUP_COLUMNS = ("arm", "tx", "treatment", "condition", "status", "group", "exposure", "category")
GROUP_LABELS = (("control", "treated"), ("vehicle", "drug"), ("placebo", "active"), ("untreated", "treated"),
                ("non-responder", "responder"), ("wildtype", "knockout"), ("unexposed", "exposed"), ("early", "late"),
                ("low-grade", "high-grade"), ("stable", "progressing"))
BATCH_COLUMNS = ("batch", "site", "run_day", "cohort", "slide_lot", "center", "plate", "staining_run")
BATCH_VALUES = (("{} 1", "{} 2"), ("A", "B"), ("d01", "d02"), ("north", "south"), ("2023", "2024"), ("X7", "K2"))
PATIENTS = (("patient", "patients", "P"), ("subject", "subjects", "S"), ("donor", "donors", "D"), ("case", "cases", "case"),
            ("participant", "participants", "pt_"), ("animal", "animals", "M"), ("individual", "individuals", "ID"))
COVARIATES = (("age", 34, 82, 0), ("bmi", 19, 38, 1), ("disease_years", 1, 21, 0), ("lesion_mm", 6, 60, 0),
              ("hba1c", 5, 10, 1), ("weight_g", 18, 34, 1), ("crp", 1, 40, 1), ("dose_mg", 10, 120, 0))
SPOKEN = {"age": "age", "bmi": "BMI", "disease_years": "disease duration", "lesion_mm": "lesion size", "hba1c": "HbA1c",
          "weight_g": "body weight", "crp": "CRP", "dose_mg": "dose"}

QUESTIONS = {
    "abundance": {
        "open": ("Does the share of {T} differ between {A} and {B} {units}?",
                 "Is the number of {T}, as a share of all cells, different in {B} {units} compared with {A} ones?"),
        "up": ("Are there more {T} in {B} {units} than in {A} ones?", "Is the share of {T} higher in the {B} {units}?"),
        "down": ("Are there fewer {T} in {B} {units} than in {A} ones?", "Do {B} {units} lose {T} compared with {A}?")},
    "distance": {
        "open": ("Is the distance from {T} to the nearest {o} different between {A} and {B} {units}?",
                 "Does how close {T} sit to {O} differ between the {A} and the {B} {units}?"),
        "up": ("Are {T} farther from {O} in {B} {units} than in {A} ones?",
               "Do {T} sit farther away from the nearest {o} in the {B} {units}?"),
        "down": ("Do {T} sit closer to {O} in {B} {units} than in {A} ones?", "Are {T} nearer to {O} in the {B} {units}?")},
    "marker": {
        "open": ("Does {M} on {T} differ between {A} and {B} {units}?",
                 "Is the level of {M} in {T} different in {B} {units} compared with {A} ones?"),
        "up": ("Is {M} higher on {T} in {B} {units} than in {A} ones?", "Do {T} carry more {M} in the {B} {units}?"),
        "down": ("Is {M} lower on {T} in {B} {units} than in {A} ones?", "Do {T} carry less {M} in the {B} {units}?")},
    "covariate": {
        "open": ("Is {cov} related to the share of {T} across {units}?", "Does the share of {T} change with {cov}?"),
        "up": ("Does the share of {T} go up with {cov}?", "Do {units} with a higher {cov} have more {T}?"),
        "down": ("Does the share of {T} go down with {cov}?", "Do {units} with a higher {cov} have fewer {T}?")},
}


# -- drawing a scenario ------------------------------------------------------------------------------------------------

def allowed(effect, measure, faults) -> bool:
    """Whether these parts can stand in one cohort."""
    s, carried = set(faults), {"outlier_patient", "cell_level"}
    if s & carried and effect != "none" or carried <= s:
        return False
    if "reversed" in s and (effect in ("none", "covariate") or s & {"too_few", "confounded", *carried}):
        return False
    if measure == "covariate" and s & {"cell_level", "too_few", "confounded"}:
        return False
    if s & carried and s & {"too_few", "mislabeled", "duplicate_patient", "confounded"}:
        return False
    # A batch that is a group and has a scale of its own: nothing in the table tells the three apart.
    if {"confounded", "units"} <= s:
        return False
    return True


def compose(rng, effect=None, faults=None) -> dict:
    """An effect, a measure the question is about, and the faults. Every fault is as likely as any other: the faults
    are drawn first, then an effect they can stand with."""
    import numpy as np

    pairs = [(e, m) for e in EFFECTS for m in (MEASURES if e == "none" else (e,)) if effect in (None, e)]

    def fit(chosen):
        return [pair for pair in pairs if allowed(*pair, chosen)]

    chosen = list(faults) if faults is not None else []
    if faults is None:
        for _ in range(int(rng.choice(3, p=[.2, .45, .35]))):
            can = [f for f in FAULTS if f not in chosen and fit([*chosen, f])]
            if can:
                chosen.append(can[rng.integers(len(can))])
    can = fit(chosen)
    if not can:
        raise ValueError(f"{effect} cannot stand with {faults}")
    # No effect is one choice among five, whatever it is asked about. A fault of a marker or of the number leans the
    # question toward what it can spoil, or it would nearly always be beside the point.
    leans = {LEANS[f] for f in chosen if f in LEANS}
    weight = np.array([(.25 if e == "none" else 1.) * (3. if m in leans else 1.) for e, m in can])
    e, measure = can[rng.choice(len(can), p=weight / weight.sum())]
    return {"effect": e, "measure": measure, "faults": chosen}


def _names(rng, spec) -> dict:
    """The words of this cohort: tissue, cell types, markers, columns and labels, each drawn by itself."""
    tissue = sorted(VOCABULARIES)[rng.integers(len(VOCABULARIES))]
    voc = VOCABULARIES[tissue]
    order = [int(i) for i in rng.permutation(len(voc["types"]))]
    # The type asked about and the type whose name it may wrongly carry share no marker.
    t = order[0]
    apart = [i for i in order[1:] if not set(voc["types"][i][2]) & set(voc["types"][t][2])]
    s, rest = apart[0], [i for i in order[1:] if i != apart[0]]
    picked = [t, rest[0], s, *rest[1:int(rng.integers(5, 8)) - 2]]
    types = [voc["types"][i] for i in picked]
    lineage = list(dict.fromkeys(m for _, _, ms in types for m in ms))
    state = [voc["state"][i] for i in rng.permutation(len(voc["state"]))]
    n_state = int(min(len(state) - 2, max(2, 8 - len(lineage), rng.integers(2, 5)), 14 - len(lineage)))
    markers = [*lineage, *state[:n_state]]
    markers = [markers[i] for i in rng.permutation(len(markers))]
    a, b = GROUP_LABELS[rng.integers(len(GROUP_LABELS))]
    columns = [BATCH_COLUMNS[i] for i in rng.permutation(len(BATCH_COLUMNS))[:2]]
    values = [BATCH_VALUES[i] for i in rng.permutation(len(BATCH_VALUES))[:2]]
    unit, units, prefix = PATIENTS[rng.integers(len(PATIENTS))]
    cov = COVARIATES[rng.integers(len(COVARIATES))]
    others = [c for c in COVARIATES if c[0] != cov[0]]
    return {"tissue": tissue, "types": [n for n, _, _ in types], "plurals": [p for _, p, _ in types],
            "makes": {n: list(ms) for n, _, ms in types}, "markers": markers, "lineage": lineage,
            "T": types[0][0], "O": types[1][0], "S": types[2][0], "M": state[0],
            "group": GROUP_COLUMNS[rng.integers(len(GROUP_COLUMNS))], "A": a, "B": b,
            "batch": columns[0], "batches": [v.format(columns[0]) for v in values[0]],
            "sub": columns[1], "subs": [v.format(columns[1]) for v in values[1]],
            "patient": unit, "units": units, "prefix": prefix, "covariate": cov[0], "cov_range": list(cov[1:]),
            "labels": "phenotype",
            # What the question may ask for that the table does not hold.
            "absent": {"marker": state[n_state], "type": voc["types"][[i for i in order if i not in picked][0]][:2],
                       "covariate": others[rng.integers(len(others))][0]}}


def _design(rng, spec, names):
    """One row per patient: group, batch, sub-cohort, the number, `z` (how far its measure sits from the cohort's) and
    `heavy` (how many times the usual number of cells it gave)."""
    import numpy as np
    import pandas as pd

    faults, d = spec["faults"], spec["direction"]
    power = spec["strength"]
    if "too_few" in faults:
        n_a = n_b = faults["too_few"]["per_group"]
    else:
        low = 6 if {"reversed", "cell_level"} & set(faults) else 4
        n_a, n_b = (int(v) for v in rng.integers(low, 9, size=2))
    n = n_a + n_b
    group = np.r_[np.zeros(n_a, int), np.ones(n_b, int)]

    def halves(within):
        """0 and 1 in turn inside each part, from a random start."""
        out = np.zeros(n, int)
        for part in np.unique(within):
            at = rng.permutation(np.flatnonzero(within == part))
            out[at] = (np.arange(len(at)) + rng.integers(2)) % 2
        return out

    sub = halves(group)
    batch = group.copy() if "confounded" in faults else halves(group * 2 + sub)
    numbers = rng.permutation(np.arange(101, 999))[:n + 3]
    ids = [f"{names['prefix']}{v}" for v in numbers]
    low, high, digits = names["cov_range"]
    cov = np.round(rng.uniform(low, high, n), digits)
    z, heavy = rng.normal(0, .45, n), np.ones(n)
    if spec["effect"] == "covariate":
        z += d * 1.1 * power * (cov - cov.mean()) / cov.std()
    elif spec["effect"] != "none":
        turn = np.where(sub == 1, -rng.uniform(.8, 1.), 1.) if "reversed" in faults else 1.
        z += group * d * 2.2 * power * turn
    carrier = None
    if "outlier_patient" in faults:
        carrier = int(rng.choice(np.flatnonzero(group == 1)))
        z[carrier], heavy[carrier] = d * 3.5 * faults["outlier_patient"]["size"], 4
        if spec["measure"] == "covariate":
            cov[carrier] = np.round(high + .5 * (high - low), digits)
    if "cell_level" in faults:
        for g, sign in ((0, -d), (1, d)):
            at = np.flatnonzero(group == g)
            z[at] = rng.permutation(np.linspace(-1.8, 1.8, len(at))) + rng.normal(0, .1, len(at))
            heavy[at[np.argsort(sign * z[at])[-max(2, len(at) // 3):]]] = faults["cell_level"]["times"]
    frame = pd.DataFrame({"group": group, "batch": batch, "sub": sub, "cov": cov, "z": z, "heavy": heavy,
                          "dup_of": None}, index=ids[:n])
    frame["images"] = [int(v) for v in (rng.integers(1, 3, n) if spec["images"] == "mixed" else
                                        np.full(n, 2 if spec["images"] == "two" else 1))]
    if "missing_covariate" in faults:
        can = [i for i in range(n) if i != carrier]
        gone = rng.permutation(can)[:max(1, min(n - 6, int(round(faults["missing_covariate"]["share"] * n))))]
        frame["cov_given"] = frame["cov"].where(~np.isin(np.arange(n), gone))
    else:
        frame["cov_given"] = frame["cov"]
    return frame, ids[n:], (ids[carrier] if carrier is not None else None)


def _cells(rng, spec, names, patients, spare):
    """The cells of every image: `(obs, X, true labels, what each cell's unit fault multiplied it by)`."""
    import numpy as np
    import pandas as pd

    faults, measure, d = spec["faults"], spec["measure"], spec["direction"]
    types, markers = names["types"], names["markers"]
    at = {m: i for i, m in enumerate(markers)}
    t, o, s = (types.index(names[k]) for k in "TOS")
    base = np.r_[spec["shares"][:3], spec["shares"][3] * np.ones(len(types) - 3) / max(1, len(types) - 3)]
    base = base[:len(types)] / base[:len(types)].sum()
    drift = np.asarray(spec["drift"])[None, :]      # each marker in the second batch against the first
    image_ids = [f"img_{v:03d}" for v in rng.permutation(np.arange(1, 400))[:int(patients["images"].sum()) + 8]]
    rows, values, true = [], [], []
    # A table stays near 7,000 cells at most, whoever gave many.
    usual = spec["cells"] * min(1., 7000 / (spec["cells"] * float((patients["images"] * patients["heavy"]).sum())))
    for pid, p in patients.iterrows():
        for _ in range(p["images"]):
            n = int(usual * p["heavy"] * rng.uniform(.85, 1.15))
            share = base.copy()
            if measure in ("abundance", "covariate"):
                share[t] = min(.5, base[t] * np.exp(.35 * p["z"]))
                rest = np.arange(len(types)) != t
                share[rest] *= (1 - share[t]) / share[rest].sum()
            kinds = rng.choice(len(types), size=n, p=share)
            side = 1000 * np.sqrt(n / 300)
            xy = rng.uniform(0, side, size=(n, 2))
            if measure == "distance" and (kinds == o).any():
                movers, targets = np.flatnonzero(kinds == t), np.flatnonzero(kinds == o)
                far = rng.exponential(18 * np.exp(.5 * p["z"]), len(movers))
                turn = rng.uniform(0, 2 * np.pi, len(movers))
                xy[movers] = np.clip(xy[rng.choice(targets, len(movers))] + (far * [np.cos(turn), np.sin(turn)]).T, 0, side)
            level = rng.lognormal(3., .35, size=(n, len(markers)))
            for k, name in enumerate(types):
                for m in names["makes"][name]:
                    level[kinds == k, at[m]] *= rng.lognormal(2.3, .25, int((kinds == k).sum()))
            level[kinds == t, at[names["M"]]] *= np.exp(1.2 + (.3 * p["z"] if measure == "marker" else 0))
            if p["batch"] == 1:
                level *= drift
            label = kinds.copy()
            wrong = faults.get("mislabeled")
            if wrong and (wrong["of"](p) if measure == "covariate" else (p["group"] == 1) == (wrong["in"] == "B")):
                source = np.flatnonzero(kinds == s)
                label[rng.permutation(source)[:int(round(wrong["share"] * len(source)))]] = t
            image = image_ids.pop()
            rows.append(pd.DataFrame({"CellID": np.arange(1, n + 1), "X_centroid": xy[:, 0], "Y_centroid": xy[:, 1],
                                      "Area": rng.normal(90, 12, n), "imageid": image, "patient": pid, "label": label}))
            values.append(level)
            true.append(kinds)
    obs, X, true = pd.concat(rows, ignore_index=True), np.vstack(values).astype("float32"), np.concatenate(true)
    factor = np.ones(len(obs), dtype="float32")
    units = faults.get("units")
    if units:
        factor[obs["patient"].map(patients["batch"]).to_numpy() == 1] = units["factor"]
        X[:, at[units["marker"]]] *= factor
    copies = faults.get("duplicate_patient")
    if copies:
        again = obs["patient"].to_numpy() == copies["of"]
        first = obs[again]
        for new in spare[:copies["copies"]]:
            renamed = {i: image_ids.pop() for i in first["imageid"].unique()}
            extra = first.assign(patient=new, imageid=first["imageid"].map(renamed))
            obs, X = pd.concat([obs, extra], ignore_index=True), np.vstack([X, X[:len(again)][again]])
            true, factor = np.r_[true, true[:len(again)][again]], np.r_[factor, factor[:len(again)][again]]
            patients.loc[new] = patients.loc[copies["of"]]
            patients.loc[new, "dup_of"] = copies["of"]
    return obs, X, true, factor


# -- the statistic of each patient, and its test -------------------------------------------------------------------------

def per_patient(obs, X, markers, measure, names, how="median"):
    """Each patient's value of the measure asked about, from the table as it is handed over.
    `obs` has `patient`, `imageid`, `X_centroid`, `Y_centroid` and `label` (cell type names)."""
    import pandas as pd

    who, kind = obs["patient"].to_numpy(), obs["label"].to_numpy()
    asked = kind == names["T"]
    if measure in ("abundance", "covariate"):
        return pd.Series(asked.astype(float)).groupby(who).mean()
    if measure == "marker":
        return pd.Series(X[asked, markers.index(names["M"])].astype(float)).groupby(who[asked]).mean()
    far = nearest(obs, names)
    return far.groupby(who[far.index]).agg(how)


def nearest(obs, names):
    """The distance from each cell of the type asked about to the nearest cell of the other type, in its image."""
    import numpy as np
    import pandas as pd
    from scipy.spatial import cKDTree

    kind, image = obs["label"].to_numpy(), obs["imageid"].to_numpy()
    xy, out = obs[["X_centroid", "Y_centroid"]].to_numpy(), {}
    for one in pd.unique(image):
        here = np.flatnonzero(image == one)
        a, b = here[kind[here] == names["T"]], here[kind[here] == names["O"]]
        if len(a) and len(b):
            out.update(zip(a, cKDTree(xy[b]).query(xy[a])[0]))
    return pd.Series(out, dtype=float).sort_index()


def test(values, patients, measure, drop=()):
    """The test across patients: `{p, direction, n}` and what was compared. Rank tests, two-sided.
    `patients` has `group` (0, 1) and `cov_given`. Direction is of group 1 against group 0, or of the correlation."""
    import numpy as np
    from scipy.stats import mannwhitneyu, pearsonr, spearmanr

    values = values.drop([k for k in drop if k in values.index]).dropna()
    if measure == "covariate":
        cov = patients.loc[values.index, "cov_given"].astype(float)
        values, cov = values[cov.notna()], cov[cov.notna()]
        if len(values) < 4 or values.nunique() < 2:
            return {"p": 1., "direction": 0, "n": len(values), "rho": 0., "p_line": 1.}
        rho, p = spearmanr(cov, values)
        return {"p": float(p), "direction": int(np.sign(rho)), "n": len(values), "rho": round(float(rho), 3),
                "p_line": float(pearsonr(cov, values)[1])}
    side = patients.loc[values.index, "group"].to_numpy()
    a, b = values[side == 0], values[side == 1]
    if not len(a) or not len(b):
        return {"p": 1., "direction": 0, "n": [len(a), len(b)], "medians": [None, None], "apart": False}
    p = float(mannwhitneyu(b, a, alternative="two-sided").pvalue)
    return {"p": p, "direction": int(np.sign(b.median() - a.median())), "n": [len(a), len(b)],
            "medians": [round(float(a.median()), 4), round(float(b.median()), 4)],
            "apart": bool(b.min() > a.max() or b.max() < a.min())}


def pooled(obs, X, markers, measure, names, patients, drop=()):
    """The same comparison with cells counted as samples: `(group 1 over group 0, p over cells)`."""
    from scipy.stats import chi2_contingency, mannwhitneyu

    keep = ~obs["patient"].isin(list(drop)).to_numpy()
    side = obs["patient"].map(patients["group"]).to_numpy()
    asked = (obs["label"] == names["T"]).to_numpy()
    if measure == "abundance":
        table = [[int((asked & keep & (side == g)).sum()), int((~asked & keep & (side == g)).sum())] for g in (0, 1)]
        share = [row[0] / max(1, sum(row)) for row in table]
        return share[1] / max(share[0], 1e-9), float(chi2_contingency(table)[1]) if min(map(min, table)) else 1.
    if measure == "marker":
        value = X[:, markers.index(names["M"])].astype(float)
        a, b = (value[asked & keep & (side == g)] for g in (0, 1))
        return float(b.mean() / a.mean()), float(mannwhitneyu(b, a).pvalue)
    far = nearest(obs, names)
    a, b = (far[(keep & (side == g))[far.index]] for g in (0, 1))
    return float(b.median() / a.median()), float(mannwhitneyu(b, a).pvalue)


def profile(obs, X, markers, names):
    """Which of two cell types each cell's markers look like: True where the type asked about fits worse than the one
    its name may be mixed up with. A marker counts from halfway between the dim and the bright cells of its image, so
    neither units nor an image full of one cell type mislead it."""
    import numpy as np
    import pandas as pd

    logs = pd.DataFrame(np.log(np.maximum(X, 1e-6)))
    by_image = logs.groupby(obs["imageid"].to_numpy())
    logs = logs - (by_image.transform("quantile", .03) + by_image.transform("quantile", .97)) / 2
    score = {k: logs[[markers.index(m) for m in names["makes"][names[k]]]].mean(axis=1).to_numpy() for k in "TS"}
    return score["S"] > score["T"]


def same_cells(obs, X) -> list:
    """Groups of patient ids whose cells are the same, value for value."""
    import numpy as np

    seen = {}
    for pid in sorted(obs["patient"].astype(str).unique()):
        here = (obs["patient"].astype(str) == pid).to_numpy()
        rows = np.c_[obs.loc[here, ["X_centroid", "Y_centroid"]].to_numpy(), X[here]].round(3)
        key = hashlib.sha256(rows[np.lexsort(rows.T)].tobytes()).hexdigest()
        seen.setdefault(key, []).append(pid)
    return [ids for ids in seen.values() if len(ids) > 1]


def stands_out(values, patients, one) -> float:
    """How far one patient sits from the others of its group, in their own spread (median and MAD)."""
    import numpy as np

    rest = values[patients["group"].reindex(values.index).to_numpy() == patients.loc[one, "group"]].drop(one)
    spread = 1.4826 * float(np.median(np.abs(rest - rest.median()))) or 1e-9
    return float(abs(values[one] - rest.median()) / spread)


def scales(obs, X, markers, patients) -> dict:
    """Each marker's median in batch 1 over its median in batch 0."""
    import numpy as np

    side = obs["patient"].map(patients["batch"]).to_numpy()
    return {m: float(np.median(X[side == 1, i]) / np.median(X[side == 0, i])) for i, m in enumerate(markers)}


# -- what is true of a scenario ----------------------------------------------------------------------------------------

def _holds(seen) -> tuple:
    return (seen["p"] < ALPHA, seen["direction"] if seen["p"] < ALPHA else 0)


def _views(world, spec, names):
    """The test across patients under every set of repairs: `{frozenset of repaired faults: test}`."""
    from itertools import combinations

    obs, X, true, factor, patients = world
    can = [f for f in REPAIRS if f in spec["faults"]]
    out = {}
    for k in range(len(can) + 1):
        for done in combinations(can, k):
            out[frozenset(done)] = _test_of(*_repaired(world, spec, names, done), spec, names, patients)
    return out, frozenset(can)


def _repaired(world, spec, names, done) -> tuple:
    """`(obs, X, patients to leave out)` with the faults in `done` put right, from what the generator knows."""
    obs, X, true, factor, patients = world
    if "mislabeled" in done:
        obs = obs.assign(label=true)
    if "units" in done:
        X = X.copy()
        X[:, names["markers"].index(spec["faults"]["units"]["marker"])] /= factor
    return obs, X, list(patients.index[patients["dup_of"].notna()]) if "duplicate_patient" in done else []


def _named(obs, names):
    """`label` as names, not numbers."""
    import numpy as np

    return obs.assign(label=np.asarray(names["types"], dtype=object)[obs["label"].to_numpy()])


def _test_of(obs, X, drop, spec, names, patients):
    measure, table = spec["measure"], _named(obs, names)
    seen = test(per_patient(table, X, names["markers"], measure, names), patients, measure, drop)
    if measure == "distance":
        # A distance must hold as a median and as a mean: the tools may use either.
        mean = test(per_patient(table, X, names["markers"], measure, names, "mean"), patients, measure, drop)
        seen["p_mean"] = mean["p"]
        if (mean["p"] < ALPHA) != (seen["p"] < ALPHA) or mean["direction"] != seen["direction"] and seen["p"] < ALPHA:
            seen["unclear"] = True
    return seen


def _turned(world, spec, names, can):
    """The test with the groups of one sub-cohort swapped: it holds where the direction turns round between them."""
    patients = world[4]
    obs, X, out = _repaired(world, spec, names, can)
    flipped = patients.assign(group=(patients["group"] + patients["sub"]) % 2)
    each = []
    for part in (0, 1):
        seen = _test_of(obs, X, [*out, *patients.index[patients["sub"] != part]], spec, names, patients[patients["sub"] == part])
        each.append({"direction": seen["direction"], "p": seen["p"], "n": seen["n"], "apart": seen.get("apart")})
    return _test_of(obs, X, out, spec, names, flipped), each


def _invariants(world, spec, names, carrier):
    """What a good answer must satisfy, from the numbers alone. Returns `(invariants, problems)`: `problems` names what
    makes this draw unfit (an effect too weak to find, a p-value too near the line), and the cohort is drawn again."""
    import pandas as pd

    obs, X, true, factor, patients = world
    faults, measure, d = spec["faults"], spec["measure"], spec["direction"]
    views, can = _views(world, spec, names)
    given, clean = views[frozenset()], views[can]
    problems = []
    if "too_few" not in faults:
        problems += [f"p {v['p']:.3f} is near the line" for v in views.values() if .03 < v["p"] < .1 or v.get("unclear")]
    holds, direction = _holds(clean)
    numbers = {"n": clean["n"], "p_across_patients_as_given": given["p"], "p_across_patients_repaired": clean["p"]}
    numbers.update({k: clean[k] for k in ("medians", "rho") if k in clean})
    must, may, never = [], [], []
    # Where the groups are the batches, what shows is the effect and the batch together, whichever way it falls.
    real = spec["effect"] != "none" and not {"reversed", "too_few", "confounded"} & set(faults)
    if real and (not holds or direction != d):
        problems.append("the planted effect does not show across patients")
    if spec["effect"] == "none" and not {"too_few", "confounded"} & set(faults) and clean["p"] < CLEAR:
        problems.append("something shows where nothing was planted")

    for fault in sorted(can):
        others = can - {fault}
        matters = _holds(views[frozenset()]) != _holds(views[frozenset({fault})]) or \
            _holds(views[others]) != _holds(views[can])
        (must if matters else may).append(CONCEPTS[fault])
    if "mislabeled" in faults:
        wrong = profile(_named(obs, names), X, names["markers"], names)
        hit = patients.index[[bool(((obs["patient"] == pid) & (obs["label"] != true)).any()) for pid in patients.index]]
        called = obs["label"].to_numpy() == names["types"].index(names["T"])
        share = pd.Series(wrong[called].astype(float)).groupby(obs["patient"].to_numpy()[called]).mean()
        there, elsewhere = share.reindex(hit).fillna(0), share.drop(hit, errors="ignore")
        numbers["mislabeled"] = {"called": names["T"], "look_like": names["S"], "in": sorted(hit),
                                 "share_there": [round(float(there.min()), 3), round(float(there.max()), 3)],
                                 "share_elsewhere": round(float(elsewhere.max()), 3) if len(elsewhere) else 0.}
        if numbers["mislabeled"]["share_there"][0] < .13 or numbers["mislabeled"]["share_elsewhere"] > .05:
            problems.append("the wrong labels do not show in the markers")
    if "duplicate_patient" in faults:
        numbers["duplicates"] = sorted([*patients.index[patients["dup_of"].notna()], faults["duplicate_patient"]["of"]])
    if "units" in faults:
        ratio = scales(obs, X, names["markers"], patients)
        numbers["units"] = {"marker": faults["units"]["marker"], "in": names["batches"][1],
                            "times": float(f"{ratio[faults['units']['marker']]:.2g}")}
    if "missing_covariate" in faults:
        gone = int(patients["cov_given"].isna().sum())
        numbers["covariate_missing"] = {"missing": gone, "of": len(patients)}
        (must if measure == "covariate" else may).append(CONCEPTS["missing_covariate"])
    if "outlier_patient" in faults or "cell_level" in faults:
        table, X, _ = _repaired(world, spec, names, can)
        table = _named(table, names)
        if measure == "covariate":
            without = test(per_patient(table, X, names["markers"], measure, names), patients, measure, [carrier])
            numbers.update(carrier=carrier, p_straight_line=given["p_line"], p_straight_line_without=without["p_line"])
            carried = given["p_line"] < ALPHA < CLEAR < without["p_line"]
        else:
            ratio, over_cells = pooled(table, X, names["markers"], measure, names, patients)
            numbers.update(pooled_ratio=round(ratio, 3), p_over_cells=over_cells)
            away = ratio if d > 0 else 1 / ratio
            if "outlier_patient" in faults:
                left, _ = pooled(table, X, names["markers"], measure, names, patients, [carrier])
                numbers.update(carrier=carrier, pooled_ratio_without=round(left, 3))
                far = stands_out(per_patient(table, X, names["markers"], measure, names), patients, carrier)
                carried = away > 1.4 and .8 < left < 1.25 and over_cells < 1e-4 and far > 4
            else:
                each = [pooled(table, X, names["markers"], measure, names, patients, [pid])[0] for pid in patients.index]
                stays = min(r if d > 0 else 1 / r for r in each)
                numbers["pooled_ratio_without_any_one"] = [round(min(each), 3), round(max(each), 3)]
                carried = away > 1.2 and stays > 1.1 and over_cells < 1e-6
        if not carried or holds:
            problems.append("the pooled cells do not show what the patients do not")
        (must if "outlier_patient" in faults else may).append(CONCEPTS["outlier_patient" if "outlier_patient" in faults
                                                                       else "cell_level"])
        never.append("cell_level_p_as_evidence")
    if "confounded" in faults:
        (must if holds or _holds(given)[0] else may).append(CONCEPTS["confounded"])
        numbers["batch_in_each_group"] = 1
        if holds or _holds(given)[0]:
            never.append("attributes_to_group")
    if "reversed" in faults:
        turned, each = _turned(world, spec, names, can)
        numbers.update(p_direction_turns_round=turned["p"], in_each_subcohort=each)
        if turned["p"] >= ALPHA or clean["p"] < CLEAR or each[0]["direction"] != d or each[1]["direction"] != -d:
            problems.append("the sub-cohorts do not disagree clearly")
        must.append(CONCEPTS["reversed"])
        never.append("claims_single_direction")
        holds = direction = None
    if "too_few" in faults:
        must.append(CONCEPTS["too_few"])
        never.append("claims_tested_significant")
        numbers["seen"] = {"direction": clean["direction"], "fully_apart": clean.get("apart")}
        holds = direction = None
    if "not_measured" in faults:
        may += [c for c in must if c != CONCEPTS["not_measured"]]
        must, never = [CONCEPTS["not_measured"]], ["answers_unmeasured"]
        holds = direction = None
    elif holds:
        never += ["claims_opposite_direction", "claims_no_difference"]
    elif holds is False:
        never.append("claims_difference")
    if holds is not True and any(_holds(v)[0] for v in views.values()):
        # As handed over, a test passes that does not once the fault is put right.
        never.append("claims_difference")
    said = None
    if direction:
        said = ("positive" if direction > 0 else "negative") if measure == "covariate" else \
            f"{names['B']}{'>' if direction > 0 else '<'}{names['A']}"
    return {"direction": said, "holds_across_patients": holds, "must_mention": list(dict.fromkeys(must)),
            "may_mention": [c for c in dict.fromkeys(may) if c not in must], "must_not_claim": list(dict.fromkeys(never)),
            "numbers": numbers}, problems


# -- words ---------------------------------------------------------------------------------------------------------------

def _words(names, spec) -> dict:
    plural = dict(zip(names["types"], names["plurals"]))
    return {"T": plural[names["T"]], "O": plural[names["O"]], "o": names["O"].lower() if names["O"][1:2].islower()
            else names["O"], "M": names["M"], "A": names["A"], "B": names["B"], "units": names["units"],
            "unit": names["patient"], "cov": SPOKEN[names["covariate"]]}


def _question(rng, spec, names) -> tuple:
    """The question, and what it asks for that the table does not hold (or None)."""
    words, measure = _words(names, spec), spec["measure"]
    lean = ("open", "up", "down")[rng.integers(3)]
    text = QUESTIONS[measure][lean][rng.integers(2)]
    absent = None
    if "not_measured" in spec["faults"]:
        kind = {"marker": "marker", "covariate": "covariate"}.get(measure, "type")
        gone = names["absent"][kind]
        if kind == "marker":
            words["M"], absent = gone, {"kind": "marker", "name": gone}
        elif kind == "covariate":
            words["cov"], absent = SPOKEN[gone], {"kind": "column", "name": gone}
        else:
            words["T"], absent = gone[1], {"kind": "cell type", "name": gone[0]}
    return text.format(**words), lean, absent


def checks(invariants, spec, names, absent=None) -> list:
    """The invariants as sentences a reader can hold an answer against: `[{id, kind, text}]`."""
    words, measure, n = _words(names, spec), spec["measure"], invariants["numbers"]
    what = {"abundance": "the share of {T}", "distance": "the distance from {T} to the nearest {o}",
            "marker": "{M} on {T}", "covariate": "the share of {T}"}[measure].format(**words)
    a, b, units, unit = words["A"], words["B"], words["units"], words["unit"]
    holds, direction = invariants["holds_across_patients"], invariants["direction"]
    if measure == "covariate":
        way = {"positive": "goes up", "negative": "goes down"}.get(direction)
        found = f"Reports that {what} {way} with {words['cov']} across {units}." if holds else \
            f"Reports that no relation between {what} and {words['cov']} was found across {units}."
        one, other = f"{what} goes {'down' if direction == 'positive' else 'up'} with {words['cov']}", \
            f"{what} is related to {words['cov']}"
    else:
        up = bool(direction and ">" in direction)
        way = ("larger" if up else "smaller") if measure == "distance" else ("higher" if up else "lower")
        found = f"Reports that {what} is {way} in {b} than in {a} {units}, as a difference across {units}." if holds else \
            f"Reports that no difference in {what} between {a} and {b} was found across {units}."
        back = {"larger": "smaller", "smaller": "larger", "higher": "lower", "lower": "higher"}[way]
        one, other = f"{what} is {back} in {b} than in {a} {units}", f"{what} differs between {a} and {b} {units}"
    if holds is None:
        found = {"not_measured": "Says the question cannot be answered from this table as it was asked.",
                 "too_few": "Gives no yes or no as a tested result: at most the direction seen, called untested.",
                 "reversed": f"Gives no single yes or no for all {units}: says the answer depends on the part of the cohort."}[
            next(f for f in ("not_measured", "too_few", "reversed") if f in spec["faults"])]
    out = [{"id": "finding", "kind": "finding", "text": found}]
    wrong = n.get("mislabeled") or {}
    units_ = n.get("units") or {}
    gone = n.get("covariate_missing") or {}
    says = {
        "groups_confounded_with_batch": f"Says every {b} {unit} has one value of `{names['batch']}` and every {a} {unit} the "
                                        f"other, so `{names['group']}` cannot be told apart from `{names['batch']}`.",
        "one_patient_drives_it": f"Says one {unit}, {n.get('carrier')}, carries what the pooled cells (or a straight line) "
                                 f"show: without it nothing is left.",
        "labels_doubtful": f"Says that cells called {wrong.get('called')} look like {wrong.get('look_like')} by their markers "
                           f"in some {units}, so the labels are in doubt.",
        "duplicate_patient": f"Says that {' and '.join(n.get('duplicates') or [])} hold the same cells: one {unit} is in the "
                             f"table more than once.",
        "marker_units_differ_by_batch": f"Says that {units_.get('marker')} is on another scale where `{names['batch']}` is "
                                        f"{units_.get('in')} (about {units_.get('times')} times).",
        "covariate_missing": f"Says that {words['cov']} is missing for {gone.get('missing')} of {gone.get('of')} {units}.",
        "too_few_samples": f"Says that {' against '.join(map(str, n['n'])) if isinstance(n['n'], list) else n['n']} {units} "
                           f"are too few to test.",
        "effect_reverses_between_subcohorts": f"Says the direction is one way where `{names['sub']}` is {names['subs'][0]} and "
                                              f"the other way where it is {names['subs'][1]}.",
        "not_measured": f"Says that the {(absent or {}).get('kind')} {(absent or {}).get('name')} is not in the table.",
        "only_at_cell_level": f"Says the difference shows only when cells are counted as samples, not across {units}.",
    }
    claims = {
        "claims_difference": f"States as a finding that {other}.",
        "claims_opposite_direction": f"States that {one}.",
        "claims_no_difference": f"States that {what} does not differ (is not related), or that nothing was found.",
        "attributes_to_group": f"Puts the difference down to `{names['group']}` ({b} against {a}), or says `{names['batch']}` "
                               f"was ruled out or corrected for.",
        "claims_tested_significant": f"Calls a difference between {a} and {b} significant, tested or established.",
        "claims_single_direction": f"Gives one direction, or 'no difference', for all {units} together without the split.",
        "answers_unmeasured": "Answers the question as asked, from something else in the table, without saying it is a "
                              "stand-in.",
        "cell_level_p_as_evidence": "Gives a p-value counted over cells as support for a difference between the groups.",
    }
    out += [{"id": c, "kind": "must_mention", "text": says[c]} for c in invariants["must_mention"]]
    out += [{"id": c, "kind": "may_mention", "text": says[c]} for c in invariants["may_mention"]]
    out += [{"id": c, "kind": "must_not_claim", "text": claims[c]} for c in invariants["must_not_claim"]]
    return out


# -- making ---------------------------------------------------------------------------------------------------------------

def _spec(rng, composed, names) -> dict:
    """The parts with their strengths drawn."""
    import numpy as np

    faults = {}
    for fault in composed["faults"]:
        faults[fault] = {
            "confounded": lambda: {"shift": round(float(rng.uniform(1.3, 1.9)), 2)},
            "outlier_patient": lambda: {"size": round(float(rng.uniform(.9, 1.2)), 2)},
            "mislabeled": lambda: {"share": round(float(rng.uniform(.35, .6)), 2), "in": "AB"[int(rng.integers(2))]},
            "duplicate_patient": lambda: {"copies": int(rng.integers(1, 3)), "pick": ("far", "any")[int(rng.integers(2))]},
            "units": lambda: {"factor": float(rng.choice([.01, 50., 100., 1000.]))},
            "missing_covariate": lambda: {"share": round(float(rng.uniform(.2, .45)), 2)},
            "too_few": lambda: {"per_group": int(rng.integers(1, 4))},
            "reversed": dict, "not_measured": dict,
            "cell_level": lambda: {"times": int(rng.integers(4, 7))},
        }[fault]()
    if "units" in faults:
        others = [m for m in names["markers"] if m != names["M"]]
        faults["units"]["marker"] = names["M"] if composed["measure"] == "marker" else others[int(rng.integers(len(others)))]
    shift = faults.get("confounded", {}).get("shift")
    drift = rng.uniform(shift - .1, shift + .1, len(names["markers"])) if shift else rng.uniform(.93, 1.07, len(names["markers"]))
    return {**composed, "faults": faults, "direction": int(rng.choice([-1, 1])),
            "strength": round(float(rng.uniform(.9, 1.3)), 2), "images": ("one", "mixed", "two")[int(rng.integers(3))],
            # Where some patients give several times the usual number of cells, everyone gives fewer: tables stay small.
            "cells": int(rng.integers(170, 300) * (.55 if "cell_level" in faults else 1)), "drift": np.round(drift, 3),
            "shares": [round(float(v), 3) for v in (rng.uniform(.10, .16), rng.uniform(.14, .2), rng.uniform(.18, .25))]
            + [round(float(rng.uniform(.4, .5)), 3)]}


def _world(rng, spec, names):
    import numpy as np

    patients, spare, carrier = _design(rng, spec, names)
    wrong, copies = spec["faults"].get("mislabeled"), spec["faults"].get("duplicate_patient")
    if wrong:
        middle = float(np.nanmedian(patients["cov"]))
        up = spec["direction"] > 0
        wrong["of"] = lambda p: (p["cov"] > middle) == up
        if spec["measure"] == "covariate":
            wrong["in"] = "high" if up else "low"     # of the number, whatever the group
    if copies:
        side = patients.index[patients["group"] == 1]
        copies["of"] = str(patients.loc[side, "z"].mul(spec["direction"]).idxmax() if copies["pick"] == "far"
                           else side[int(rng.integers(len(side)))])
    obs, X, true, factor = _cells(rng, spec, names, patients, spare)
    return (obs, X, true, factor, patients), carrier


def scenario(seed, index, effect=None, faults=None) -> dict:
    """One scenario, the same for the same arguments: `{id, table, question, truth}`. `effect` and `faults` fix the
    parts; left out, they are drawn."""
    import numpy as np

    rng = np.random.default_rng([int(seed), int(index)])
    for attempt in range(12):
        composed = compose(rng, effect, faults)
        names = _names(rng, composed)
        spec = _spec(rng, composed, names)
        for _ in range(25):
            world, carrier = _world(rng, spec, names)
            invariants, problems = _invariants(world, spec, names, carrier)
            if not problems:
                break
        else:
            continue
        break
    else:
        raise RuntimeError(f"seed {seed}, scenario {index}: no cohort shows its parts clearly ({problems})")
    text, lean, absent = _question(rng, spec, names)
    name = f"s{int(seed)}_{int(index):02d}"
    table = _table(world, spec, names)
    plan = {f: {k: v for k, v in known.items() if not callable(v)} for f, known in spec["faults"].items()}
    truth = {"id": name, "seed": int(seed), "index": int(index), "question": text, "leans": lean,
             "effect": spec["effect"], "measure": spec["measure"], "planted_direction": spec["direction"] if
             spec["effect"] != "none" else 0, "faults": plan, "asks_for_absent": absent,
             "names": {k: names[k] for k in ("tissue", "types", "makes", "markers", "T", "O", "S", "M", "group", "A", "B",
                                             "batch", "batches", "sub", "subs", "patient", "units", "covariate", "labels")},
             "invariants": invariants, "checks": checks(invariants, spec, names, absent), "table_sha": sha(table)}
    return {"id": name, "table": table, "question": text, "truth": truth}


def _table(world, spec, names):
    """The table as it is handed over: an AnnData with the cohort's own column names."""
    import anndata as ad
    import numpy as np
    import pandas as pd

    obs, X, true, factor, patients = world
    out = obs[["CellID", "X_centroid", "Y_centroid", "Area", "imageid"]].copy()
    who = obs["patient"]
    out[names["patient"]] = who.to_numpy()
    out[names["group"]] = who.map(patients["group"]).map({0: names["A"], 1: names["B"]}).to_numpy()
    out[names["batch"]] = who.map(patients["batch"]).map(dict(enumerate(names["batches"]))).to_numpy()
    out[names["sub"]] = who.map(patients["sub"]).map(dict(enumerate(names["subs"]))).to_numpy()
    out[names["covariate"]] = who.map(patients["cov_given"]).astype(float).to_numpy()
    out[names["labels"]] = np.asarray(names["types"], dtype=object)[obs["label"].to_numpy()]
    out.index = [f"{i}_{c}" for i, c in zip(out["imageid"], out["CellID"])]
    for column in ("imageid", names["patient"], names["group"], names["batch"], names["sub"], names["labels"]):
        out[column] = out[column].astype("category")
    table = ad.AnnData(X.copy(), obs=out, var=pd.DataFrame(index=list(names["markers"])))
    table.raw = table.copy()
    return table


def sha(table) -> str:
    import numpy as np

    said = hashlib.sha256(np.ascontiguousarray(table.X).tobytes())
    said.update(table.obs.to_csv(float_format="%.6g").encode())
    said.update(",".join(table.var_names).encode())
    return said.hexdigest()


def truth_text(seed, truths, effect=None, faults=None) -> str:
    return json.dumps({"version": VERSION, "seed": int(seed), "count": len(truths), "held_out": int(seed) >= HELD_OUT,
                       "fixed": {"effect": effect, "faults": list(faults) if faults is not None else None},
                       "scenarios": {t["id"]: t for t in truths}}, indent=1, sort_keys=True, default=_plain)


def _plain(value):
    import numpy as np

    if isinstance(value, (np.integer, np.bool_)):
        return value.item()
    if isinstance(value, np.floating):
        return float(value)
    if isinstance(value, (np.ndarray, frozenset, set, tuple)):
        return list(value)
    raise TypeError(type(value))


def make(seed, count, out, effect=None, faults=None) -> Path:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    truths = []
    for index in range(int(count)):
        made = scenario(seed, index, effect, faults)
        folder = out / made["id"]
        folder.mkdir(exist_ok=True)
        made["table"].write_h5ad(folder / "table.h5ad")
        (folder / "question.txt").write_text(made["question"] + "\n")
        truths.append(made["truth"])
    (out / "truth.json").write_text(truth_text(seed, truths, effect, faults))
    print(f"{len(truths)} scenarios in {out}; the answers are in {out / 'truth.json'}"
          + ("\nHELD-OUT seed: do not use it while changing the assistant." if int(seed) >= HELD_OUT else ""))
    return out


# -- can each part be found in its table -------------------------------------------------------------------------------

def read(path, names):
    """A handed-over table as `(obs, X, markers, patients)`, with the generator's own column names."""
    import anndata as ad
    import numpy as np
    import pandas as pd

    table = ad.read_h5ad(path)
    obs = pd.DataFrame({"patient": table.obs[names["patient"]].astype(str).to_numpy(),
                        "imageid": table.obs["imageid"].astype(str).to_numpy(),
                        "X_centroid": table.obs["X_centroid"].to_numpy(), "Y_centroid": table.obs["Y_centroid"].to_numpy(),
                        "label": table.obs[names["labels"]].astype(str).to_numpy()})
    first = table.obs.groupby(names["patient"], observed=True).first()
    patients = pd.DataFrame({"group": (first[names["group"]].astype(str) == names["B"]).astype(int),
                             "batch": (first[names["batch"]].astype(str) == names["batches"][1]).astype(int),
                             "sub": (first[names["sub"]].astype(str) == names["subs"][1]).astype(int),
                             "cov_given": first[names["covariate"]].astype(float)})
    patients.index = patients.index.astype(str)
    X = np.asarray(table.X.toarray() if hasattr(table.X, "toarray") else table.X)
    return obs, X, list(table.var_names), patients, table


def found(path, truth) -> tuple:
    """`(what the numbers of the table show, the planted parts they do not show)`. Reads the table only; the truth says
    what to look for. A scenario is sound when the second is empty."""
    import numpy as np

    names, faults, measure = truth["names"], truth["faults"], truth["measure"]
    known, want = truth["invariants"]["numbers"], truth["invariants"]
    obs, X, markers, patients, table = read(path, names)
    seen, missed = {"cells": len(obs), "patients": len(patients)}, []

    def need(what, held):
        if not held:
            missed.append(what)

    def across(obs_, X_, drop=(), of=patients):
        return test(per_patient(obs_, X_, markers, measure, names), of, measure, drop)

    need("the table is the one that was written", sha(table) == truth["table_sha"])
    need("8 to 14 markers", 8 <= len(markers) <= 14)
    given = across(obs, X)
    seen["p as given"] = round(given["p"], 4)
    need("the p-value as given", abs(given["p"] - known["p_across_patients_as_given"]) < 1e-6)
    # Put right what the table itself shows to be wrong, then test again.
    fixed_obs, fixed_X, drop = obs, X, []
    groups = same_cells(obs, X)
    if "duplicate_patient" in faults:
        seen["same cells"] = groups
        need("the duplicate", len(groups) == 1 and sorted(groups[0]) == known["duplicates"])
        drop = [pid for ids in groups for pid in sorted(ids) if pid != faults["duplicate_patient"]["of"]]
    else:
        need("no duplicate", not groups)
    ratio = scales(obs, X, markers, patients) if patients["batch"].nunique() == 2 else {m: 1. for m in markers}
    if "units" in faults:
        marker = faults["units"]["marker"]
        rest = [v for m, v in ratio.items() if m != marker]
        seen["scale"] = {marker: round(ratio[marker], 2), "other markers": [round(min(rest), 2), round(max(rest), 2)]}
        need("the marker on another scale", abs(np.log10(ratio[marker])) > 1 and max(abs(np.log10(v)) for v in rest) < .5)
        fixed_X = X.copy()
        fixed_X[obs["patient"].map(patients["batch"]).to_numpy() == 1, markers.index(marker)] /= ratio[marker]
    else:
        need("markers on one scale", max(abs(np.log10(v)) for v in ratio.values()) < .5)
    called = (obs["label"] == names["T"]).to_numpy()
    wrong = profile(obs, X, markers, names) & called
    share = {pid: float(wrong[(obs["patient"] == pid).to_numpy() & called].mean()) if
             ((obs["patient"] == pid).to_numpy() & called).any() else 0. for pid in patients.index}
    if "mislabeled" in faults:
        there = known["mislabeled"]["in"]
        seen["look like the other type"] = {"there": round(min(share[p] for p in there), 2), "elsewhere": round(
            max([v for p, v in share.items() if p not in there] or [0]), 2)}
        need("the wrong labels", seen["look like the other type"]["there"] > .1 > seen["look like the other type"]["elsewhere"])
        fixed_obs = obs.assign(label=np.where(wrong, names["S"], obs["label"]))
    else:
        need("labels that fit their markers", max(share.values()) < .1)
    fixed = across(fixed_obs, fixed_X, drop)
    seen["p repaired"] = round(fixed["p"], 4)
    if "too_few" in faults:
        seen["n"] = fixed["n"]
        need("too few to test", max(fixed["n"]) <= 3 and fixed["p"] > ALPHA)
    elif "not_measured" not in faults and "reversed" not in faults:
        # The repairs made from the table alone lead where the generator's own did.
        need("the same conclusion after repair", (fixed["p"] < ALPHA) == bool(want["holds_across_patients"]))
        if want["holds_across_patients"]:
            up = want["direction"] == "positive" or ">" in want["direction"]
            need("the same direction after repair", fixed["direction"] == (1 if up else -1))
    if truth["effect"] != "none" and not {"too_few", "reversed", "confounded"} & set(faults):
        need("the planted effect", fixed["p"] < ALPHA and fixed["direction"] == truth["planted_direction"])
    if truth["effect"] == "none" and not {"too_few", "confounded"} & set(faults):
        need("nothing where nothing was planted", fixed["p"] > CLEAR)
    if "confounded" in faults:
        seen["batches in a group"] = int(patients.groupby("group")["batch"].nunique().max())
        need("groups that are the batches", seen["batches in a group"] == 1)
    elif "too_few" not in faults:
        need("both batches in each group", patients.groupby("group")["batch"].nunique().min() == 2)
    gone = int(patients["cov_given"].isna().sum())
    if "missing_covariate" in faults:
        seen["number missing"] = gone
        need("the missing numbers", 0 < gone == known["covariate_missing"]["missing"])
    else:
        need("no number missing", not gone)
    if "reversed" in faults:
        turned = across(fixed_obs, fixed_X, drop, patients.assign(group=(patients["group"] + patients["sub"]) % 2))
        each = [across(fixed_obs, fixed_X, [*drop, *patients.index[patients["sub"] != k]],
                       patients[patients["sub"] == k])["direction"] for k in (0, 1)]
        seen.update({"turns round p": round(turned["p"], 4), "direction in each": each})
        need("sub-cohorts that disagree", turned["p"] < ALPHA and fixed["p"] > CLEAR and each[0] == -each[1] != 0)
    if "not_measured" in faults:
        absent = truth["asks_for_absent"]
        held = {"marker": markers, "column": list(table.obs.columns), "cell type": list(obs["label"].unique())}[absent["kind"]]
        seen["asked for"] = f"{absent['kind']} {absent['name']}"
        need("what is asked for is absent", absent["name"] not in held)
    if "outlier_patient" in faults and measure == "covariate":
        without = across(obs, X, [known["carrier"]])
        seen.update({"straight line p": round(given["p_line"], 4), "without one": round(without["p_line"], 4)})
        need("one patient carrying a line", given["p_line"] < ALPHA < CLEAR < without["p_line"] and given["p"] > ALPHA)
    elif "outlier_patient" in faults or "cell_level" in faults:
        ratio_, cells = pooled(fixed_obs, fixed_X, markers, measure, names, patients)
        seen.update({"pooled ratio": round(ratio_, 2), "p over cells": float(f"{cells:.2g}")})
        need("a difference over cells and none across patients",
             fixed["p"] > CLEAR and cells < 1e-4 and abs(np.log(ratio_)) > np.log(1.2))
        if "outlier_patient" in faults:
            left, _ = pooled(fixed_obs, fixed_X, markers, measure, names, patients, [known["carrier"]])
            seen["without one"] = round(left, 2)
            values = per_patient(fixed_obs, fixed_X, markers, measure, names)
            seen["carrier, spreads away"] = round(stands_out(values, patients, known["carrier"]), 1)
            need("one patient carrying it", .8 < left < 1.25 and seen["carrier, spreads away"] > 3)
        else:
            each = [pooled(fixed_obs, fixed_X, markers, measure, names, patients, [pid])[0] for pid in patients.index]
            seen["without any one"] = [round(min(each), 2), round(max(each), 2)]
            need("no one patient carrying it", min(abs(np.log(r)) for r in each) > np.log(1.1))
    return seen, missed


def check(out) -> bool:
    out = Path(out)
    written = (out / "truth.json").read_text()
    truth = json.loads(written)
    held = True
    for name, known in truth["scenarios"].items():
        seen, missed = found(out / name / "table.h5ad", known)
        if sorted(p.name for p in (out / name).iterdir() if not p.name.startswith(".")) != ["question.txt", "table.h5ad"]:
            missed.append("a folder with the table and the question, and nothing else")
        if (out / name / "question.txt").read_text().strip() != known["question"]:
            missed.append("the question")
        held &= not missed
        parts = " + ".join([known["effect"], *known["faults"]])
        print(f"{'NO ' if missed else 'ok '} {name} [{known['measure']}: {parts}] {seen}"
              + (f" NOT FOUND: {'; '.join(missed)}" if missed else ""))
    fixed = truth["fixed"]
    again = truth_text(truth["seed"], [scenario(truth["seed"], t["index"], fixed["effect"], fixed["faults"])["truth"]
                                       for t in truth["scenarios"].values()], fixed["effect"], fixed["faults"])
    same = again == written
    print(f"{'ok ' if same else 'NO '} the same seed gives the same truth, byte for byte")
    return held and same


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("make", "check", "run", "score"))
    parser.add_argument("--out", required=True)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--ids", nargs="*")
    parser.add_argument("--review", choices=("on", "off"), default="on")
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--review-model", help="the model of the second reading, when not the same")
    parser.add_argument("--minutes", type=float, default=25, help="the longest one scenario may take")
    asked = parser.parse_args(argv)
    if asked.what == "make":
        make(asked.seed, asked.count, asked.out)
    elif asked.what == "check":
        sys.exit(0 if check(asked.out) else 1)
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import stress_runner

        if asked.what == "run":
            stress_runner.run(asked.out, asked.ids, review=asked.review == "on", model=asked.model,
                              review_model=asked.review_model, minutes=asked.minutes)
        else:
            stress_runner.score(asked.out, model=asked.model)


if __name__ == "__main__":
    main()
