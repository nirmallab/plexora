"""second_regions.py -- a second window for the patients of the two smallest groups (PATIENTS), chosen by the same rule.

    second_regions.py <orion folder> <scimappro checkout> <regions.json to write>

selectRegions.py's own score (tools/tutorialData in the SCIMAP Pro checkout), its best window that does not touch the first
one, and with at least a tenth of it tumor by Pan-CK as well as by the H&E classes. Reads only what select/ already holds."""
import json, sys
from pathlib import Path
import numpy as np
orion, sm, out = map(Path, sys.argv[1:4]); sys.path.insert(0, str(sm / "tools/tutorialData"))
import csv, selectRegions as s
PATIENTS = ["C16", "C23", "C33", "C34", "C35", "C27", "C30", "C37", "C39", "C40"]
first = {r["patient"]: r for r in json.loads((orion / "select/regions.json").read_text())["candidates"]}
clinical = {r["Specimen ID"]: r for r in csv.DictReader(open(orion / "inspect/clinical.csv"))}
got = []
for p in PATIENTS:
    r = first[p]; z = np.load(orion / f"select/levels/{r['folder']}.npz"); planes = {k: z[k] for k in s.USED}; scale = float(z["scale"])
    classes = s.classMapFor(clinical[p], r["folder"], s.classMaps(orion / "select/classes"), orion / "select/classes")
    cell = planes["Hoechst"].shape[1] * scale / classes.shape[1]; size = max(3, int(round(r["size"] / cell)))
    for tier in range(len(s.TIERS)):
        good, _, maps = s.score(planes, classes, size, tier)
        ck = s.windowMeans(s.blockMean(s.positive(planes["Pan-CK"]), classes.shape), size); good[ck < 0.1] = -np.inf
        yy, xx = np.indices(good.shape); good[(abs(yy - r["y"] / cell) < size) & (abs(xx - r["x"] / cell) < size)] = -np.inf
        if np.isfinite(good).any(): break
    y, x = np.unravel_index(np.argmax(good), good.shape)
    e = {**{k: r[k] for k in ("patient", "folder", "image", "pixelSize", "size")}, "imageid": p + "b", "x": int(x * cell), "y": int(y * cell), "score": round(float(good[y, x]), 2), "tier": tier}
    print(p, e["score"], tier, f"tumour {maps['class_TUM'][y, x]:.2f}, Pan-CK {ck[y, x]:.2f}, immune {maps['immune'][y, x]:.2f}"); got.append(e)
out.write_text(json.dumps({"regions": [], "candidates": got}, indent=1))
