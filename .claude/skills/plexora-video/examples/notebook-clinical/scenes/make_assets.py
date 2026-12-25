"""Scene assets for "Outcomes", from the filmed data.

    python make_assets.py <demo dir> <out dir> <a state's data (.h5ad)> <logo.svg>

  data.js   window.DATA = {patients: [{id, mmr, back, days, died, cd8}], cuts: [{at, p}]}: each patient's outcome and
            share of CD8 T cells (%), and the log-rank p of splitting them at each place, fewest T cells first
"""
import json, shutil, sys
from pathlib import Path
import h5py, numpy as np, pandas as pd
from anndata.io import read_elem
from scimappro.cl._logRank import logRank

src, out, data, logo = (Path(a) for a in sys.argv[1:5]); out.mkdir(parents=True, exist_ok=True)
f = h5py.File(data, "r")
sheet = pd.read_csv(src / "patients_outcomes.csv", keep_default_na=False)
who = dict(zip(sheet.image, sheet.patient)); sheet = sheet.drop_duplicates("patient").set_index("patient")
obs = lambda c: np.asarray(read_elem(f["obs"][c])).astype(str)
o = pd.DataFrame({"p": [who[i] for i in obs("imageid")], "k": obs("celltypes")})
cd8 = pd.crosstab(o.p, o.k, normalize="index")["CD8 T cell"] * 100
order = cd8.sort_values().index
days, back = sheet["Recurrence days"].astype(float), sheet.Recurred == "yes"
cuts = [{"at": i, "p": float(logRank(days[order].to_numpy(), back[order].to_numpy().astype(int), np.where(np.arange(len(order)) < i, "low", "high").astype(object))["pval"])} for i in range(5, len(order) - 4)]
patients = [{"id": p, "mmr": sheet.MMR[p], "back": bool(back[p]), "days": float(days[p]), "died": sheet.Died[p] == "yes", "cd8": round(float(cd8[p]), 3)} for p in order]
(out / "data.js").write_text("window.DATA = " + json.dumps({"patients": patients, "cuts": cuts}, separators=(",", ":")) + ";\n")
shutil.copy(logo, out / "logo.svg"); print([(c["at"], round(c["p"], 4)) for c in cuts])
