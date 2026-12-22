"""Sample_01.csv for the Cell Explorer video: C34's own cell table (markers, position,
shape) plus the columns an analysis adds, taken from the Orion bundle's spatial
checkpoint for the same cells (matched on CellID): phenotype, leiden and spatialDomains.

    python make_table.py <C34.csv> <orion-crc_checkpoint_spatial.h5ad> <out.csv>
"""
import sys

import anndata as ad
import pandas as pd

cells, h5, out = sys.argv[1:4]
d = pd.read_csv(cells)
a = ad.read_h5ad(h5, backed="r")
o = a.obs[a.obs["imageid"].astype(str) == "C34"]
o = o[["CellID", "phenotype", "leiden", "spatialDomains"]].copy()
o["CellID"] = o["CellID"].astype(int)
o["leiden"] = o["leiden"].astype(int)
o["spatialDomains"] = o["spatialDomains"].astype(str).str.replace("domain_", "Domain ")
m = d.merge(o, on="CellID", how="inner")      # the cells the analysis labelled
m.to_csv(out, index=False)
print(len(d), "cells;", int(m["phenotype"].notna().sum()), "with a phenotype")
print(m["phenotype"].value_counts().to_dict())
print(m["spatialDomains"].value_counts().to_dict())
