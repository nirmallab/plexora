"""The patient sheet with outcomes: the last video's patients.csv plus what happened to each patient.

    python outcomes.py <the Orion tutorial data> <demo dir>

Reads inspect/clinical.csv (HTAN, Lin et al. 2023; one row per patient, C01 = P01). `Recurrence` and `Death` are the
events: `PFSCensor` and `OSCensor` are 1 when a patient left WITHOUT the event, so they read backwards as events.
Writes <demo dir>/patients_outcomes.csv.
"""
import csv, re, sys
from pathlib import Path
orion, demo = Path(sys.argv[1]), Path(sys.argv[2])
clinical = {r["Specimen ID"]: r for r in csv.DictReader(open(orion / "inspect" / "clinical.csv"))}
rows, yes = list(csv.DictReader(open(demo / "patients.csv"))), {"1": "yes", "0": "no"}
with open(demo / "patients_outcomes.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow([*rows[0], "Recurred", "Recurrence days", "Died", "Survival days", "Stage", "Age"])
    for r in rows:
        c = clinical["C" + r["patient"][1:]]
        w.writerow([*r.values(), yes[c["Recurrence"]], c["PFSDays"], yes[c["Death"]], c["OSDays"],
                    re.match("[IV]+", c["Stage At Diagnosis"]).group(), c["Age"]])
print(demo / "patients_outcomes.csv")
