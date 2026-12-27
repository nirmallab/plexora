"""Each image's share of each cell type, with its patient and groups, from the notebook's working data.

    python shares.py <state M's data (.h5ad)> <shares.csv>
"""
import sys
import anndata as ad, pandas as pd

o = ad.read_h5ad(sys.argv[1], backed="r").obs
n = pd.crosstab(o.imageid, o.celltypes); p = n.div(n.sum(axis=1), axis=0); p.columns = [str(c) for c in p.columns]
p.join(o.groupby("imageid", observed=True)[["patient", "MMR", "Group"]].first()).to_csv(sys.argv[2])
