"""The demo folder of build_demo_data.sh: tables without Argo550 (no antibody on it), images, masks, patients.csv.

Groups, from the paper's Supplementary Table 3: MMR (IHC); Group, the deficient tumors, then the proficient ones split by
recurrence; TIL, the pathologist's grade of the lymphocytes in the tumor; Side, right or left colon."""
import csv, shutil, subprocess, sys
from pathlib import Path
orion, out = map(Path, sys.argv[1:3])
clinical = {r["Specimen ID"]: r for r in csv.DictReader(open(orion / "inspect/clinical.csv"))}
RIGHT = {"Cecum", "Ascending", "Appendix", "Hepatic Flexure", "Transverse"}
rows = []
def copy(a, b):
    if not b.exists() or b.stat().st_size != a.stat().st_size:
        subprocess.run(["cp", "-c", str(a), str(b)], check=True)      # a clone: no space
for p, r in sorted(clinical.items()):
    if p == "C15":                    # a mucinous tumor: its window is muscle and lymphocytes, with no tumor to compare
        continue
    for k in ("", "b"):               # "b": the second region of ten patients (second_regions.py)
        n = p[1:] + k
        old, new = orion / "bundle/staging/cells" / f"{p}.csv", orion / "cohort" / f"{p}{k}.csv"
        if not k and old.exists() and p != "C39":
            table, image, mask = old, orion / f"bundle/publish/orion-crc_{p}.ome.tif", orion / f"bundle/publish/orion-crc_{p}_cellMask.ome.tif"
        elif new.exists():
            table, image, mask = new, orion / f"cohort/{p}{k}.ome.tif", orion / f"cohort/{p}{k}_mask.ome.tif"
        else:
            continue
        got = list(csv.reader(open(table))); keep = [i for i, h in enumerate(got[0]) if h != "Argo550"]
        with open(out / f"CRC/CRC_{n}.csv", "w", newline="") as f:
            csv.writer(f, lineterminator="\n").writerows([[x[i] for i in keep] for x in got])
        copy(image, out / f"Images/CRC_{n}.ome.tif"); copy(mask, out / f"Images/CRC_{n}_mask.ome.tif")
        mmr = "dMMR" if "absent" in r["MMRIHC"].lower() else "pMMR"
        group = "dMMR" if mmr == "dMMR" else "pMMR, recurred" if r["Recurrence"] == "1" else "pMMR, no recurrence"
        rows.append([f"CRC_{n}", f"P{p[1:]}", mmr, group, r["TIL"], "Right" if r["Location"] in RIGHT else "Left"])
with open(out / "patients.csv", "w", newline="") as f:
    csv.writer(f, lineterminator="\n").writerows([["image", "patient", "MMR", "Group", "TIL", "Side"], *rows])
from collections import Counter
one = list({r[1]: r for r in rows}.values())
print(len(rows), "images,", len(one), "patients;", *(dict(Counter(r[k] for r in one)) for k in (2, 3, 4)), dict(Counter((r[2], r[5]) for r in one)))
