"""The mixed model's numbers against statsmodels, and what counting images does when there is nothing to find.

    PYTHONPATH=<SCIMAP Pro> python model.py <shares.csv>

lme4.R (R, lme4 and pbkrtest; run beside shares.csv) is the second independent fit.
"""
import sys, warnings
import numpy as np, pandas as pd
import statsmodels.formula.api as smf
from scipy import stats
from scimappro._stats import randomIntercept

warnings.filterwarnings("ignore")
d = pd.read_csv(sys.argv[1], index_col=0); T = [c for c in d if c not in ("patient", "MMR", "Group", "Side", "TIL", "batch")]
Y = d[T].to_numpy() * 100; who, names = pd.factorize(d.patient, sort=True); n = len(names); mm = (d.MMR == "dMMR").to_numpy()


def bh(p):
    p = np.asarray(p, float); o = np.argsort(p); q = np.empty(len(p))
    q[o] = np.minimum(1, np.minimum.accumulate((p[o] * len(p) / np.arange(1, len(p) + 1))[::-1])[::-1]); return q


ours = randomIntercept(Y, np.column_stack([np.ones(len(d)), mm.astype(float)]), who); rows = []
for j, t in enumerate(T):
    m = smf.mixedlm("y ~ g", pd.DataFrame({"y": Y[:, j], "g": mm.astype(float)}), groups=d.patient.to_numpy()).fit(reml=True, method=["lbfgs", "powell", "nm"])
    rows.append((t, m.params["g"], m.bse["g"], 2 * stats.t.sf(abs(m.params["g"] / m.bse["g"]), n - 2), ours["pval"][j, 1], m.converged))
r = pd.DataFrame(rows, columns=["type", "effect", "se", "p", "p SCIMAP Pro", "converged"]).set_index("type")
r["adjusted"], r["adjusted SCIMAP Pro"] = bh(r["p"]), bh(r["p SCIMAP Pro"]); print(r.round(4).to_string())

means = pd.DataFrame(Y).groupby(who).mean().to_numpy(); rng = np.random.default_rng(1); hits = []
for _ in range(4000):
    g = np.zeros(n, bool); g[rng.choice(n, 5, replace=False)] = True; i = g[who]
    hits.append([stats.mannwhitneyu(Y[i], Y[~i], axis=0).pvalue < .05, stats.mannwhitneyu(means[g], means[~g], axis=0).pvalue < .05,
                 randomIntercept(Y, np.column_stack([np.ones(len(d)), i.astype(float)]), who)["pval"][:, 1] < .05])
print("\n4,000 shuffles of which 5 patients are dMMR: false alarms at 0.05, %")
f = pd.DataFrame(100 * np.mean(hits, axis=0).T, index=T, columns=["images", "patients", "mixed model"]); f.loc["mean"] = f.mean(); print(f.round(1).to_string())
