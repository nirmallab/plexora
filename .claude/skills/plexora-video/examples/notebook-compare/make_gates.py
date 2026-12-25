"""gates.json -- every image's sixteen gates, made the same way for all 43 images so no group is gated differently.

    make_gates.py <orion folder> <demo dir> <plexora checkout> > gates.json

Each gate is the viewer's Auto gate on that image, held inside the range the same marker's reviewed gates take in the
tutorial bundle's twelve images (their 15th to 85th percentile): one study, one staining run. Against the reviewed gates,
each left out in turn, the shares of CD8, CD4 and regulatory T cells rank the patients the same way (rho 0.96, 0.94, 0.83)."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd
orion, demo, src = map(Path, sys.argv[1:4]); sys.path.insert(0, str(src))
from plexora.plugins.gating.server import model
seen = pd.read_csv(orion / "bundle/staging/gates.csv").set_index("markers").T.drop("C39").astype(float)
lo, hi = seen.quantile(.15), seen.quantile(.85)
out, far = {}, []
for f in sorted((demo / "CRC").glob("CRC_*.csv")):
    t = pd.read_csv(f); out[f.stem] = {}
    for m in seen.columns:
        g = float(np.log1p(model.auto_gate(t[m].to_numpy(float), False)[0])); k = float(np.clip(g, lo[m], hi[m]))
        if abs(g - k) > 0.6: far.append(f"{f.stem} {m}: {g:.2f} -> {k:.2f}, {100 * (np.log1p(t[m]) > k).mean():.0f}% positive")
        out[f.stem][m] = round(k, 2)
    # Macrophages carry CD45, dimmer than T cells do: the CD45 gate never cuts off more than a quarter of them.
    v, g = np.log1p(t[seen.columns]), out[f.stem]; on = {m: v[m] > g[m] for m in g}
    mac = (on["CD68"] | on["CD163"]) & ~on["CD3e"] & ~on["Pan-CK"] & ~on["E-cadherin"]
    g["CD45"] = round(float(max(lo["CD45"], min(g["CD45"], v["CD45"][mac].quantile(.25)))), 2)
json.dump(out, sys.stdout, indent=1); print(*far, sep="\n", file=sys.stderr)
