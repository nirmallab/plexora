# Batch correction (narrated tutorial)

A tool in depth: do my samples need it, did it work, what did it cost, and what must I never do with the result. This
folder rebuilds it with the skill's kit (`../../kit`). Re-run it after a UI change. When a control moves, fix its selector
in `ui.js` or in the take.

```bash
bash fetch.sh <source folder>                                   # the small files of GEO GSE234713, about 0.2 GB
python -I demo_data.py <source folder> /Users/Shared/PlexoraBatches <scimappro folder>
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --only 40-types       # re-record a take, then join
```

Needs a SCIMAP Pro after 0.1.47 (`pp.batchMetrics(nShuffles=)`: mixing against shuffled batches, per batch and per cell
type). On a busy machine `export PV_WAIT_SCALE=6`.

## Data

GEO **GSE234713**: Garrido-Trigo et al., "Macrophage and neutrophil heterogeneity at single-cell spatial resolution in
human inflammatory bowel disease", Nature Communications 14, 4506 (2023), doi 10.1038/s41467-023-40156-6, CC BY 4.0.
CosMx spatial RNA of nine colon samples, one a patient: 3 healthy, 3 Crohn's disease, 3 ulcerative colitis; 458,981
cells, 980 genes. The study's own cell types, put into 15: IgA and IgG plasma cells and inflammatory fibroblasts are kept
apart here. The study's table does not say which samples were run together.

## Story

7:00. Look first. Check what it cost. Compare on the original values.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | Nine people on one map; two days in the lab; the slide back; the trap; three questions. | a01-a05 | |
| 10-look | 1 Look first | The UMAP by cell type, two islands of epithelial cells; by sample, the small one is mostly two people. | b01-b03 | P |
| 20-run | 2 Run it | Batch, Harmony or ComBat, Cell labels, run. | c01-c03 | P |
| 30-read | 3 Did it work? | Before and after; mixing 31% to 57%. | d01 d02 | B |
| 34-halves | 3 (scene) | Each sample cut in two scores 68% to 95%: the correction helps, and some difference stays. | d03 | |
| 36-who | 3 | "Little to correct"; By batch. | d04 d05 | B |
| 40-types | 4 What did it cost? | By cell type: IgA plasma cells moved in with IgG plasma cells. | e01-e03 | B |
| 50-settings, 52-strength (scene) | 5 How strong | Mixing strength 0, 2 and 10; ComBat. | f01-f03 | B |
| 60-use, 62-map | 6 What it changes | UMAP takes the corrected values; the new map; genes stay as they are. | g01-g03 | B, U |
| 64-flip | 6 (scene) | IGHG1, healthy against IBD, turned around by ComBat. | g04 | |
| 70-design | 7 (scene) | Which column; both groups on every slide. | h01 h02 | |
| 88-claim | 8 (scene) | What may be said, and what may not. | i01 i02 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`states.sh` makes A, P, B, U (filmed) and T, Z, K (strength 10, strength 0, ComBat: numbers of the scenes) through the
app's own steps; `snap.sh` saves and loads them. `scenes/make_assets.py` reads the scenes' numbers from them.

## Facts on screen

- Normalize to 200 counts a cell, then the log, as in `../notebook-prepare` ("From counts to a map"), which compares the
  two targets on this same data. The first version of this video used 10,000 and said 36% to 70%: keep the two agreeing.
- PCA & neighbors: every gene, 20 components, 15 neighbors. Both UMAPs with seed 0. Harmony by sample, strength 2,
  checked on the cell types.
- Mixing (iLISI against sample names shuffled inside each cell type): 31% before, 57% after; per sample 17-48% before,
  48-68% after. Strength 0: 54%, 10: 58%. ComBat: 39%.
- Neighbors of a cell's own type: 65% before; 63%, 60%, 56% at strength 0, 2 and 10; ComBat 60%.
- IgA plasma cells beside their own kind: 53% before; 49%, 44%, 39%; ComBat 47%. IgG plasma cells beside them: 17% to 26%
  at strength 2. Epithelial cells: 87% to 86%.
- IgG plasma cells: 93,641, of them 96% from the six people with Crohn's or colitis.
- Each sample cut at its middle (up to 20,000 cells, uncorrected, two draws): 68% to 95% (median draw). So 57% is short
  of what no batch effect scores, and nothing here says if the rest is the lab or the people.
- The small epithelial island of the first UMAP: 6,778 cells, 91% of them from Colitis_A and Crohns_B. On the corrected
  map 92% and 97% of those two people's epithelial cells are in the big island. On the map, IgG plasma cells beside IgA
  plasma cells go from 18% to 30%.
- IGHG1 in IgG plasma cells, mean of the logged values per person: 5 of 6 with IBD above every healthy one (medians 2.6
  and 1.7). ComBat's values: healthy 3.8, IBD 1.9. Not a test: three healthy people.

## Traps found while filming

- Never rebase or edit Python in the checkout while takes record: each take restarts the server from it. Never edit
  `states.sh` while it runs: bash reads it as it goes.
- The map's Color by list is `.sm-pick-item`, not the forms' `.sm-ui-opt`; a labels column's choice is titled
  "cell_type · from the file".
- The Batch menu lists a `batch` column: SCIMAP Pro's own number for each joined file, the same thing as the sample.
