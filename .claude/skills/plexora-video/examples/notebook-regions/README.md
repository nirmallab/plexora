# Compare two regions (narrated tutorial)

Video 19 of the notebook series, a tool in depth: what differs between a tumor and the tissue around it, from ROIs drawn on
the images. ROIs, Cell composition split by ROI, Marker expression between two ROIs, and Compare groups on the result. This
folder rebuilds it with the skill's kit (`../../kit`). Re-run it after a UI change. When a control moves, fix its selector in
`ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 52-heat        # re-record a take, then join
```

It starts from the Compare groups video: its demo folder (`/Users/Shared/PlexoraCompare`) and its state A (cells named, no
region). Build `../notebook-compare` in the same work dir first, or link its `snaps`, `home` and `lic`. Needs a SCIMAP Pro
after 0.1.47 (`reference`, `omit` and `measure` of `sp.roiEnrichment`, `pl.roiContrast`). Port 8797.

## The regions

We drew them for this tutorial: 130 outlines, Tumor and Stroma, on 41 of the 43 images, in `rois/regions.py` (image pixels).
They were placed by eye on nuclei, Pan-CK and SMA only, with every immune stain off, the same way on each image: a Tumor
outline holds solid tumor, a Stroma outline the tissue between or beside it, and neither crosses an edge that is not clear.
CRC_33 and CRC_33b (one patient) are not drawn: no part is clearly tumor. CRC_23 has only a Tumor region; its patient's
other image has both. They are not a pathologist's reading. `rois/make.py` writes them as the notebook's own save.

## Story

Which immune cells get into the tumor? Against the stroma, everything but the tumor cells looks low. But the regions were
drawn by the tumor cells, and shares add to 100. Leave the tumor cells out, and two types differ: Tregs and CD4 T cells. Then
the markers: most of what differs inside a cell type is the light of the cells beside it.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | The question; Pan-CK, SMA, and the two outlines on a real tumor. | a01-a03 | |
| 10-rois | 1 The regions | The outlines on the images, then the ROIs step. | b01 | R0 |
| 20-add, 22-all | 2 Compare the cells | Cell composition split by ROI, compared with Stroma; every type but one is lower. | c01-c02 | R0, R1 |
| 30-trap | 3 Leave out the tumor (scene) | What a region is drawn by is in it; shares add to 100. | d01 | |
| 32-leave, 34-again | 3 | Leave out = Epithelial, run again; Treg and CD4 T cell are left. | d02-d03 | R1, R2 |
| 40-patients, 42-area | 4 Patient by patient | Each patient's two shares; then cells per mm². | e01-e02 | R2 |
| 50-markers, 52-heat | 5 The markers | Tumor against Stroma, within each cell type. | f01-f02 | R2, R3 |
| 54-light | 5 (scene) | One CD8 T cell between tumor cells. | f03 | |
| 56-rows | 5 | Reading along a row; Ki67. | f04 | R3 |
| 60-add, 62-two, 64-three | 6 Between groups | The composition by repair status, then over three groups. | g01-g03 | R3, G2, G3 |
| 75-claim | 7 What you can say (scene) | What may be said, and what may not. | h01-h02 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

Length 5:25. Chapters: 0:00 the question, 0:31 the regions, 0:50 compare the cells, 1:16 why a region holds what it was drawn
by, 1:39 leave out the tumor, 2:12 patient by patient, 2:36 cells per mm², 2:53 the markers, 3:15 the heatmap, 3:30 light
from the next cell, 3:44 along a row, 4:04 groups of patients, 4:34 three groups, 4:45 what you can say, 5:12 to remember.

## State between takes

`states.sh` makes R0 to R3, G2 and G3 from A through the app's own steps (its header says what each holds); `snap.sh` saves
and loads them. 42-area and 50-markers run their step on film.

## Facts on screen

- 33 patients, 43 images, 204,829 cells; 130 ROIs on 41 images, 32 patients with both regions, 9 of them with two images.
  45,036 cells in Tumor, 45,126 in Stroma.
- The middle patient's Tumor is 91.5% tumor cells, the Stroma 1.5%.
- Every type counted: Epithelial higher in 32 of 32 patients, the other ten lower, each passes. None of it says who gets in.
- Epithelial left out: Treg 0.34 times its share in the Stroma (26 of 32 patients lower, adjusted p 0.00024), CD4 T cell 0.36
  times (adjusted p < 0.0001). Macrophage 0.68 (adjusted p 0.058); CD8 T cell 1.04 (adjusted p 0.86).
- The patient at 43% Tregs in the tumor (P10) has 28 cells there that are not tumor cells, 12 of them Tregs.
- Per mm²: all ten lower in Tumor.
- Markers, within each cell type: 44 of 160 marker and cell type pairs pass, over 22 patients with enough cells. Pan-CK is
  2.6 times as bright in the CD8 T cells of the Tumor (12 of 12 patients); Pan-CK is higher in 6 of 10 types, E-cadherin in 7.
  Ki67 in CD8 T cells 1.7 times.
- dMMR (4 patients) against pMMR (28): B cells 0.1 times as many against the stroma, adjusted p 0.015; no other passes. B
  cells are 1.2% of all cells. Over three groups no row passes (B cells 0.15); of the pairs of groups, only dMMR against pMMR
  recurred does, for B cells.
- The intro's tumor is CRC_04, whole; the CD8 T cell of 54-light is in its Tumor 1, its Pan-CK about the middle of the CD8 T
  cells there.

## Traps found while filming

- Never rebase or edit Python in the checkout while takes record: each take restarts the server from it.
- A region drawn by a marker holds that marker. Compare the other cells: Leave out.
- With few cells in a region, a plain pseudocount turns a type that is absent there into "more": `sp.roiEnrichment` adds the
  same share to both sides, so the ratio falls on the side the shares do.
- Two regions must not overlap: cells in both get the name of both, and a region of its own.
- A press aims at where its target is when the cursor sets off: never while the page still scrolls, and a menu's choice
  only once the menu is open (`opened`).
- After a new SUMMARY_VERSION the first look at each step makes its summary again.
- The narration's times come from the pauses in the voice; a new voice moves them.
