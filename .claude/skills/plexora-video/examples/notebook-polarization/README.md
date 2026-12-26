# Cell polarization (narrated tutorial)

Video 10 of the notebook series, a tool in depth: what facing a neighbor means, how it is scored, every view and its
options, the trap at the edge of a tumor nest, the tissue, cell types, and how to compare a pair between groups. This
folder rebuilds it with the skill's kit (`../../kit`). Re-run it after a UI change. When a control moves, fix its
selector in `ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 30-pair        # re-record a take, then join
```

It starts from the Compare groups video: its demo folder (`/Users/Shared/PlexoraCompare`) and its state A (cells named,
no spatial step). Build `../notebook-compare` in the same work dir first, or link its `snaps`, `home` and `lic`. Needs a
SCIMAP Pro after 0.1.47. Port 8797.

Length 7:37. Chapters: which way a cell faces 0:00, how it is measured 0:32, run it 1:29, the heatmap 2:33, the edge of a nest 3:07, one pair 3:35, on the tissue 4:36, cell types 5:19, compare groups 5:40, what you can say 6:58.

## Story

Trust one square, not a whole row. Check every patient. Then look inside the cell.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | One T cell, its PD-1 on one side, PD-L1 next to it; the arrow, the score, 2,000 cells turned the same way. | a01-a08 | |
| 10-run | 1 Run it | Advanced analysis, Cell polarization, its settings, Run. | b01-b05 | A |
| 20-heat | 2 The heatmap | Rows and columns, gray, blank and hatched, CD163's blue squares. | c01-c03 | K0 |
| 22-edge, 24-nest, 26-row | 2 | Pan-CK's red row; the nest on the image (CRC_27); the row again. | c04-c05 | K0 |
| 30-pair | 3 One pair | PD-1 toward PD-L1: Significant only off, This marker in each image, Group images by. | d01-d03 | K0 |
| 34-distance, 36-rose | 3 | By distance, Rose. | d04-d05 | K0 |
| 40-tissue, 42-overlay | 4 On the tissue | See in tissue in CRC_35; Strength, Heatmap; Image overlay down to one cell. | e01-e04 | K0 |
| 50-set, 52-types | 5 Cell types | Toward: Cell types, run again. | f01-f02 | K0, K1 |
| 60-add, 62-all | 6 Between groups | 428 pairs by MMR: none passes. | g01-g02 | K0, K3 |
| 64-choose, 65-few | 6 | One pair named first: 2 patients against 11, not tested. | g03-g04 | K3, K4 |
| 66-side, 68-three | 6 | Left against right; three groups. | g05-g06 | K5, K6 |
| 75-claim | 7 What you can say (scene) | What may be said, and what may not. | h01-h02 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`states.sh` makes K0 to K6 from A through the app's own steps; `snap.sh` saves and loads them.

## Facts on screen

- 33 patients, 43 images, 204,829 cells, 16 markers, 11 types; 0.325 µm a pixel, so 60 px is 20 µm. The run took 50 s.
- 25 of 828 pairs pass. CD163 points away from CD8a (-0.024, adjusted p 0.01), CD31, CD45 and CD45RO.
- Pan-CK in Epithelial passes toward 9 neighbors at once: the edge of a nest.
- PD-1 toward PD-L1: tested in 17 images, toward in 15; 2,032 cells, 13 patients; mean +0.031, adjusted p 0.17. 27% of
  the cells point within 45 degrees of PD-L1, 24% straight away, 25% by chance. Strongest with PD-L1 about 35 px away.
- PD-L1 points away from CD8 T cells (-0.019, adjusted p 0.048).
- By MMR: 428 pairs tested, every adjusted p is 1. PD-1 toward PD-L1: 2 dMMR against 11 pMMR patients, not tested.
  Right (5) against Left (8): -0.020 (-0.056 to +0.021), p 0.52.

## Traps found while filming

- Never rebase or edit Python in the checkout while takes record: each take restarts the server from it.
- Cell polarization is in Advanced analysis, not in the list on the left.
- A take whose first cue reads the plot needs a wait for it: under load the figures draw after the page.
- The Image overlay card in the panel belongs to the step under the pointer: wait for the right step's name first.
- Arrows are averaged over a square until single cells are visible: zoom in before talking about one.
- The cell on the overlay is CRC_35, about 216, 1032 (image pixels), at 10x.
