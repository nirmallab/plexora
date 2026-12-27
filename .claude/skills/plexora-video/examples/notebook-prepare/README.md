# From counts to a map (narrated tutorial)

Three tools in depth: Normalize, PCA & neighbors, UMAP. How a table of counts becomes a map of the cells, and how much of
that map to believe. This folder rebuilds it with the skill's kit (`../../kit`). Re-run it after a UI change. When a
control moves, fix its selector in `ui.js` or in the take.

```bash
bash fetch.sh <source folder>                                   # the small files of GEO GSE234713, about 0.2 GB
python -I demo_data.py <source folder> /Users/Shared/PlexoraPrepare <scimappro folder>
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --only 42-read        # re-record a take, then join
```

Needs a SCIMAP Pro after 0.1.47 (`pp.pca(covariate=)`: without it no bar is amber and there is no note about the counts).
On a busy machine `export PV_WAIT_SCALE=6`.

## Data

GEO **GSE234713**: Garrido-Trigo et al., "Macrophage and neutrophil heterogeneity at single-cell spatial resolution in
human inflammatory bowel disease", Nature Communications 14, 4506 (2023), doi 10.1038/s41467-023-40156-6, CC BY 4.0.
CosMx spatial RNA of nine colon samples, one a patient: 3 healthy, 3 Crohn's disease, 3 ulcerative colitis; 458,981
cells, 980 genes and 19 negative control probes; the study's own cell types, put into 13.

**The picture is drawn.** The study's microscope images are in archives of 28 GB and were not downloaded. Each cell's
outline (the study's own) is filled with the mean stain the study measured in it: DNA, PanCK, CD45, CD3. The video's
description says so.

## Story (about 7:00)

How do I get from the table to a picture I can read, and how much of that picture can I believe?

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | The map and its far island; the table; two real plasma cells scaled to one total; the log. | a01-a05 | |
| 10-add, 12-held | 1 Normalize | One number, 10,000. What the cells held before, a box a person; the log layer; not for proteins. | b01-b04 | O, A |
| 20-pattern | (scene) | Genes that go together become one score: PCA. | c01 | |
| 22-pca, 24-follows, 25-stretch | 2 Fewer numbers | Components, variable genes. How many: the bars go flat. The first bar follows the counts (0.93), because 190 counts were stretched to 10,000. | c02-c05 | A, D |
| 26-fix, 28-after | 3 Fix the total | 200 instead of 10,000, both steps again. No amber bar; the note. | c06 c07 | D, P |
| 30-web | (scene) | Fifteen cells most alike in genes: the web. | d01 | |
| 40-umap, 42-read | 4 The map | Color by, seed. By type, by PIGR, by total counts. | e01-e04 | P, U |
| 50-settings | 5 Other settings (scene) | The same cells with 5, 15 and 100 neighbors, minimum distance 0, 0.1 and 0.5, and another seed. | f01-f03 | |
| 60-island, 64-patient | 6 The far island | A loop round it: many types, one person, one field. The map by patient. | g01-g05 | U |
| 88-claim | 7 What you can believe (scene) | Four sentences, right or not; what reads the web and the log layer next. | h01-h03 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`states.sh` makes O, A, D, P and U from the demo folder through the app's own steps; `snap.sh` saves and loads them.
`scenes/make_assets.py` needs state U loaded: it draws the scenes' maps from the notebook's own components (seed 0 is the
app's map exactly).

## Facts on screen

- The middle cell held 190 counts; by person from 92 (Crohns_A) to 340 (Crohns_B).
- Two plasma cells of Healthy_B, 166 and 332 counts: IGKC 32 and 63, IGHA1 27 and 56, JCHAIN 22 and 46.
- Normalized to 10,000, component 1 follows the counts per cell at 0.93. To 200, component 2 is highest, 0.63.
- 20 components hold 15.6% of the variance at 10,000, 22.2% at 200.
- 50 components instead of 20: the clusters agree with the study's types about as well (adjusted Rand index 0.31 and
  0.35 at 10,000; 0.35 and 0.33 at 200), and the two clusterings differ from each other (0.58).
- The far island: 1,578 cells, 97% of Colitis_B, 96% of one field; plasma cells 46%, B cells 17%, fibroblasts 14%;
  median 117 counts.
- The small island at the upper left: 98% epithelial, from Colitis_A (3,463 cells), Crohns_B (2,629), Crohns_C (489).
- The dark mixed parts of the map: 41,479 cells with a median of 77 counts, and 14,640 with 43.

## Traps found while filming

- Never rebase or edit Python in the checkout while takes record: each take restarts the server from it.
- Prepare finds blocks of imaging fields and reads them as tissue pieces; `prep.mjs pieces crc one` answers that they are
  one sample. Without it nine patients become dozens of samples.
- The panel on the right belongs to the step under the pointer: fold the others and wait for its views first.
- A view or a Color by chosen in a take is saved in the notebook: load the state again before the next one.
- Going to Image overlay moves the page back to its top: the take scrolls to the step again.
