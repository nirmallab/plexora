# Spatially variable genes (narrated tutorial)

A tool in depth: which genes have a place in the tissue, which of them only follow a cell type, does it hold in every
patient, and does it change between groups. This folder rebuilds it with the skill's kit (`../../kit`). Re-run it after a
UI change. When a control moves, fix its selector in `ui.js` or in the take.

```bash
bash fetch.sh <source folder>                                   # the small files of GEO GSE234713, about 0.2 GB
python -I demo_data.py <source folder> /Users/Shared/PlexoraPattern <scimappro folder>
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --only 52-kept        # re-record a take, then join
```

Needs a SCIMAP Pro after 0.1.47 (the ranking across images, `pl.spatiallyVariableFeatures(kind=)`). On a busy machine
`export PV_WAIT_SCALE=6`.

## Data

GEO **GSE234713**: Garrido-Trigo et al., "Macrophage and neutrophil heterogeneity at single-cell spatial resolution in
human inflammatory bowel disease", Nature Communications 14, 4506 (2023), doi 10.1038/s41467-023-40156-6, CC BY 4.0.
CosMx spatial RNA of nine colon samples, one a patient: 3 healthy, 3 Crohn's disease, 3 ulcerative colitis; 458,981
cells, 980 genes and 19 negative control probes; the study's own cell types, put into 13.

**The picture is drawn.** The study's microscope images are in archives of 28 GB and were not downloaded. Each cell's
outline (the study's own) is filled with the mean stain the study measured in it: DNA, PanCK, CD45, CD3. The video says so
(d01), and so does its description.

## Story (6:40)

Look at the strength, not the p value. Take the cell types out. Count patients.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | Two genes with the same average, one with a place; a cell and its six neighbors; the score; nearly every gene and every control probe passes a test. | a01-a07 | |
| 10-add | 1 Set it up | The nine people; Neighbors, Genes, Count each, run. | b01 b02 | A |
| 30-rank | 2 The ranking | Patients as dots, the controls' line, 265 genes; PIGR clicked. | c01-c03 | K1 |
| 40-tissue | 3 On the tissue | PIGR round every crypt; Cell types: the epithelial cells are there too. | d01 d02 | K1 |
| 50-set, 52-kept | 4 Without the cell types | Within each cell type, run again; Cell type or not. | e01-e04 | K1, K2 |
| 54-top, 56-leak | 4 | KRT20 only at the top of the crypts; the antibody genes leak. | e05 e06 | K2 |
| 60-images | 5 Patient by patient | By image; AQP8 strong in one person, KRT20 in eight of nine; Varies most. | f01-f03 | K2 |
| 64-knn, 66-geary | 6 Other settings | 20 neighbors; Geary's C. | g01 g02 | K3, K1 |
| 70-add, 72-all, 74-samples, 76-three | 7 Between groups | Healthy against IBD, every patient's score, three groups, Values. | h01-h04 | K1, K4, K5 |
| 85-claim | 8 What you can say (scene) | What may be said, and what may not. | i01 i02 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`states.sh` makes A and K1 to K5 from the demo folder through the app's own steps; `snap.sh` saves and loads them.

## Facts on screen

- Intro (Healthy_B): PSAP 1.14 and KRT20 1.23 copies a cell; Moran's I 0.11 and 0.55. In Colitis_A (49,232 cells) 961 of
  980 genes and 19 of 19 control probes have an adjusted p below 0.05.
- Six nearest, median of nine patients: IGHA1 0.49, IGKC 0.47, PIGR 0.42, KRT8 0.33, EPCAM 0.30, KRT20 0.25. 265 of 980
  genes are more patterned than every control probe across the patients (adjusted p < 0.05).
- Within each cell type: 203 genes. PIGR 0.42 to 0.14, EPCAM 0.30 to 0.09, KRT20 0.25 to 0.17 (past the controls in 8 of
  9, adjusted p 0.017), AQP8 0.15 to 0.13 but not shown across patients (adjusted p 0.065): 0.48 in Healthy_B, 0.01 to
  0.03 in Colitis_A, Colitis_B, Crohns_A and Crohns_B.
- 20 nearest: 19 of the top 20 genes are the same (rank correlation 0.96 over all genes), IGHA1 0.49 to 0.39.
- Healthy (3) against IBD (6): 592 patterned genes tested, none passes. IGHG1 0.33 higher in IBD (95% interval -0.11 to
  +0.58). With these numbers the smallest p there can be is 0.024 before it is adjusted.
- The leak: IGHA1 in epithelial cells rises with the plasma cells among their neighbors (Healthy_B 0.53, 0.89, 1.10, 1.55
  for none to many).

## Traps found while filming

- Never rebase or edit Python in the checkout while takes record: each take restarts the server from it.
- Prepare finds blocks of imaging fields and reads them as tissue pieces; `prep.mjs pieces crc one` answers that they are
  one sample. Without it nine patients become dozens of samples.
- The panel on the right belongs to the step under the pointer: fold the others and wait for its views first.
- On the overlay choose Filled: outlines nearly vanish in a DSF 3 render although a draft shows them.
- AQP8 looks like the best example in Healthy_B and does not hold across the patients. Check a gene in By image first.
