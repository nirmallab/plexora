# Find markers (narrated tutorial)

A tool in depth: which genes set a cluster apart, which of them can name it, does it hold in every patient, and does it
change between groups. This folder rebuilds it with the skill's kit (`../../kit`). Re-run it after a UI change. When a
control moves, fix its selector in `ui.js` or in the take.

```bash
bash fetch.sh <source folder>                                   # the small files of GEO GSE234713, about 0.2 GB
python -I demo_data.py <source folder> /Users/Shared/PlexoraMarkers <scimappro folder>
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --only 40-inout       # re-record a take, then join
```

Needs a SCIMAP Pro after 0.1.47 (`sc.rankFeatures(imageId=)`, `pl.rankFeatures(style="samples" | "share")`). On a busy
machine `export PV_WAIT_SCALE=6`.

## Data

GEO **GSE234713**: Garrido-Trigo et al., "Macrophage and neutrophil heterogeneity at single-cell spatial resolution in
human inflammatory bowel disease", Nature Communications 14, 4506 (2023), doi 10.1038/s41467-023-40156-6, CC BY 4.0.
CosMx spatial RNA of nine colon samples, one a patient: 3 healthy, 3 Crohn's disease, 3 ulcerative colitis; 458,981
cells, 980 genes and 19 negative control probes; the study's own cell types, put into 13.

**The picture is drawn.** The study's microscope images are in archives of 28 GB and were not downloaded. Each cell's
outline (the study's own) is filled with the mean stain the study measured in it: DNA, PanCK, CD45, CD3. The video says so
(d01), and so does its description.

## Story (7:07)

What is cluster 8? Look at the AUROC, not the p value. Check the cells outside. Count patients.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | A cluster is only a number; what a marker is; pairs of cells and the AUROC; 975 of 980 genes pass in a cluster with no marker. | a01-a06 | |
| 10-add | 1 Set it up | The nine people; Groups, Count each, run. | b01 b02 | C |
| 20-top | 2 Top markers | The bars; cluster 8 and its suggested name; cluster 6 and its empty bars. | c01-c03 | M |
| 30-tissue | 3 On the tissue | EPCAM pressed, on Healthy_B; Color to Groups, Alt-click cluster 8: the same place. | d01 d02 | M |
| 40-inout, 42-leak | 4 Inside and outside | Cluster 7: CD74 is common outside too, C1QC and CD163 are not. Cluster 1: an antibody gene. | e01-e04 | M |
| 50-across, 52-varies, 54-one | 5 Patient by patient | Cluster 8 holds in all nine; LCN2 and OLFM4 vary; cluster 10 is one patient's cells. | f01-f04 | M |
| 60-views, 62-test | 6 Other views | Heatmap, table; t-test or Wilcoxon. | g01 g02 | M |
| 70-name | 7 Name the clusters | A suggestion taken, a name typed, two left alone, saved. | h01 h02 | M |
| 80-compare, 82-none, 84-people, 86-three | 8 Between groups | Healthy against IBD, every patient, three groups. | i01-i04 | M, G2, G3 |
| 88-claim | 9 What you can say (scene) | What may be said, and what may not. | j01 j02 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`states.sh` makes A, C, M, G2 and G3 from the demo folder through the app's own steps; `snap.sh` saves and loads them.

## Facts on screen

- 458,981 cells, 11 clusters (Leiden, resolution 0.6, every gene, 20 components, 15 neighbors).
- Counting cells, 9,971 of 10,780 tests have an adjusted p below 0.05. Cluster 6 (91,272 cells, the largest; median 85
  RNA counts a cell, the lowest of the eleven): 975 of 980 genes pass, best AUROC 0.54 (FOS), none holds across patients.
- The pairs in the intro are real cells: exact AUROC of KRT8 in cluster 8 0.93, FOS in cluster 6 0.54 (ties count half).
  The app's t-test estimates the AUROC from the means and spreads (KRT8 0.95, EPCAM 0.94); Wilcoxon counts it (0.93,
  0.88). Of the top 20 genes 12 to 20 a cluster are the same.
- Cluster 8 (73,890 cells): PIGR 0.96, KRT8 0.95, EPCAM 0.94, higher in 9 of 9 patients, adjusted p 0.01. The study's own
  labels, not shown: 99% of these cells are epithelial.
- Cluster 7: CD74 0.92 (99% inside, 43% outside), C1QC (86%, 17%), CD163 (66%, 9%). The study: 80% macrophages.
- Cluster 1: IGHG1 0.83, 94% inside, 52% outside.
- Cluster 8, varies most: LCN2 0.55 to 0.99, OLFM4 0.55 to 0.99 from patient to patient.
- Cluster 10: 1,608 cells, 1,570 from Colitis_B; compared inside 2 of 9 patients.
- Healthy (3) against IBD (6): 510 markers tested (AUROC 0.6 or more, in at least 10% of the cluster), none passes. OLFM4
  in cluster 8 is 0.25 higher in IBD (95% interval +0.08 to +0.42, adjusted p 0.51); the smallest p there can be is 0.024
  before it is adjusted. Three against three: 0.1.

## Traps found while filming

- Never rebase or edit Python in the checkout while takes record: each take restarts the server from it.
- Prepare finds blocks of imaging fields and reads them as tissue pieces; `prep.mjs pieces crc one` answers that they are
  one sample. Without it nine patients become dozens of samples.
- The panel on the right belongs to the step under the pointer: fold the others and wait for its views first.
- The cluster chosen in Across samples and In and outside is one setting, and it is saved: choose cluster 0 and Top
  markers before saving M again.
- MZT2A looks like a marker of cluster 6 with Wilcoxon (0.64) and is not: nearly every cell has it, and it only weighs
  more in cells with little RNA (median 0.53 inside a patient).
