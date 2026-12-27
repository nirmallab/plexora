# What each tumor is made of (narrated tutorial)

Video 24 of the notebook series: Cell composition, Cell density and Marker expression, one question asked three ways.
This folder rebuilds it with the skill's kit (`../../kit`). Re-run it after a UI change. When a control moves, fix its
selector in `ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> bash build.sh <work dir>      # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 20-two         # re-record a take, then join
```

It starts from the Compare groups video: its demo folder (`/Users/Shared/PlexoraCompare`) and its state A (cells named,
no spatial step). Build `../notebook-compare` in the same work dir first, or link its `snaps`, `home` and `lic`. SCIMAP
Pro 0.1.47 is enough. Port 8797.

## Story

Two colon tumors. Tumor cells are 54% of one and 34% of the other, and the second has more of them. Share, cells per
mm² and brightness are three questions, and a finding belongs to the one that was asked.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | The two tumors, the share and the number of their tumor cells, three ways to measure. | a01-a03 | |
| 10-add, 12-share | 1 The share | Cell composition, run; Stacked share in the order of the tumor cells. | b01 b02 | A, P1 |
| 20-two | 2 Per mm² | The two tumors: the share, then cells per mm²; In your result; how the area is measured. | c01-c03 | P1 |
| 30-patients, 34-plots | 3 Every patient | A bar per patient, by MMR, in the order of CD8 T cells; the other plots. | d01-d03 | P1 |
| 40-of | 4 A share of what? | Macrophages of all cells, then of the immune cells. | e01 e02 | P1 |
| 50-bright | 5 How brightly | Marker expression, By image, in macrophages: CD163, and T cell markers that are not theirs. | f01-f03 | P2 |
| 60-add, 62-share, 64-area, 66-three | 6 Between groups | Compare groups: the share, per mm², three groups. | g01-g04 | P2, P3, P4, P5 |
| 75-claim | 7 What you can say (scene) | What may be said, and what may not. | h01 h02 | |
| 90-end | (scene) | The three questions, then the logo card. | z01 | |

5:50 long. Chapters: 0:00 two tumors, 0:28 three ways to measure, 0:44 add the tool, 0:55 the share, 1:13 why it can mislead,
1:29 per mm², 1:57 one bar for each patient, 2:32 which plot, 2:55 a share of what, 3:27 how brightly, 3:58 spillover, 4:18
compare groups, 4:42 per mm², 4:55 three groups, 5:05 what you can say.

## State between takes

`states.sh` makes P1 (Cell composition), P2 (and Marker expression) and P3 to P5 (Compare groups: the share by MMR, cells
per mm² by MMR, the share by Group) from A through the app's own steps; `snap.sh` saves and loads them.

## Facts on screen

- 33 patients (10 with two images), 43 images, 204,829 cells, 11 cell types, 16 markers.
- CRC_05 (pMMR): 2,543 cells on 0.48 mm², 1,375 of them tumor (54%, 2,895 per mm²). CRC_34b (dMMR): 6,744 on 0.49 mm²,
  2,323 tumor (34%, 4,741 per mm²). The app names the pair of samples where the two disagree the most.
- Tumor cells: 80% of CRC_29, 15% of CRC_39b.
- Macrophages in the two: 14% and 27% of all cells; 71% and 45% of the immune cells (7 types); 741 and 3,784 per mm².
- In macrophages (log1p means): CD163 6.21 and 6.26. In CRC_34b CD8a is 3.0 SD above the average image, CD3e 2.3,
  CD20 1.8; 13 of 16 markers are up.
- CD8 T cells, dMMR (5 patients) against pMMR (28): 3.6 times the share, adjusted p 0.03, the only one of 11 types.
  Per mm²: +485, p 0.0095, adjusted 0.11, none passes. Three groups, the share: CD8 T cells and B cells, both 0.04.
- P23's two images: tumor 74% and 49%.

## Traps found while filming

- Never rebase or edit Python in the checkout while takes record: each take restarts the server from it.
- The kind a chart is ordered by stands at the bottom of the bars. Order by the one you will talk about.
- "Immune" is a cell the gates could not name further; CRC_27 is half of it, which is why it is not the example.
- A new FIGURE_VERSION draws every figure of a loaded state again: the first take after it waits longer.
- The narration's times come from the pauses in the voice; a new voice moves them.
