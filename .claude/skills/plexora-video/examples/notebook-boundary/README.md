# Boundaries: the edge of a tumor (narrated tutorial)

A tool in depth: draw a tumor region, find its edge, see which cell types stand there, check it on the tissue, move the
line, and compare the edge between groups of patients. This folder rebuilds it with the skill's kit (`../../kit`).
Re-run it after a UI change. When a control moves, fix its selector in `ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 30-edge        # re-record a take, then join
```

It starts from the Compare groups video: its demo folder (`PLEXORA_DEMO_DIR`) and its state A (cells named, no spatial
step). Build `../notebook-compare` in the same work dir first, or link its `snaps`, `home` and `lic`. Needs a SCIMAP Pro
after 0.1.47 (`sp.boundaryAnalysis(focus=)`). On a busy machine `export PV_WAIT_SCALE=6`.

Length 6:52. Chapters: where a tumor ends 0:00, the inner and outer edge 0:30, what is expected there 0:49, the region 1:20, run it
1:54, who stands at the edge 2:28, by distance 3:09, image by image 3:44, on the tissue 4:00, move the line 4:32, compare
groups 4:58, what you can say 6:13.

## Story

Check the region. Move the line. Count patients, not cells.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | A real window of CRC_04: the tumor, its CD8 T cells, one cell and its neighbors, the two sides of the edge, what is expected there. | a01-a07 | |
| 10-areas, 12-look | 1 The region | Cell aggregates at 60 px, then its patches on the image. | b01-b03 | A, K0 |
| 20-run | 2 Run it | Boundaries: Regions, Edge of, More settings, Run. | c01-c03 | K0 |
| 30-edge | 3 At the edge | The heatmap: inside, inner edge, outer edge. | d01-d03 | K1 |
| 32-depth, 34-makeup, 36-images | 3 | By distance; What sits on each edge; By image, Group images by, Where. | d04-d06 | K1 |
| 40-overlay, 42-other | 4 On the tissue | Image overlay: Place, then Cell types; a second patient. | e01-e03 | K1 |
| 50-set, 52-again | 5 Move the line | Radius 120 px, run again, the same map. | f01-f02 | K1, K2 |
| 60-add, 62-all | 6 Between groups | Every type at the edge by MMR. | g01-g02 | K1, K3 |
| 64-choose, 65-one | 6 | CD8 T cell, outer edge alone. | g03-g04 | K3, K4 |
| 66-share, 68-three | 6 | How much of the tumor is edge; three groups. | g05-g06 | K5, K6 |
| 75-claim | 7 What you can say (scene) | What may be said, and what may not. | h01-h02 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`states.sh` makes K0 to K6 from A through the app's own steps; `snap.sh` saves and loads them.

## Facts on screen

- 33 patients, 43 images, 204,829 cells, 11 types; 0.325 µm a pixel, so 60 px is about 20 µm.
- Places at 60 px: inside 72,754, inner edge 10,436, outer edge 11,809, outside 109,830 (edge 10.9% of cells). At
  120 px the edge is 20.6%.
- Outer edge, against the share outside: CD4 T cells 0.53x (fewer in 27 of 32 patients, adjusted p < 0.0001), CD8 T
  cells 0.68x (20 of 29, adjusted p 0.040). Inner edge: Macrophage 1.17x (adjusted p 0.0003). At 120 px: CD4 0.68x
  (adjusted p < 0.0001), CD8 0.63x (adjusted p 0.003).
- CD8 T cells are 6.7% of the cells outside and 1.4% of those inside; about 25% of the inside cells that are not
  Epithelial.
- CD8 T cells inside the patches: 41% of them in CRC_04, 5% in CRC_34b.
- By MMR (5 dMMR, 28 pMMR patients): 30 scores, none passes. CD8 T cell at the outer edge alone: 0.93x (96% interval
  0.44x to 2.1x), p 0.98. Share of the tumor that is edge: 6.2 points more in dMMR (-1.3 to +16), adjusted p 0.17.
- Three groups (5, 5 and 23 patients): 23 of 30 rows could be tested, lowest adjusted p 0.62; the other rows are gray.

## Traps found while filming

- Never rebase or edit Python in the checkout while takes record: each take restarts the server from it.
- Boundaries and Cell aggregates are in Advanced analysis, not in the list on the left.
- The panel on the right belongs to the step under the pointer: fold the others and wait for the step's number first.
- Cell aggregates has no More settings; Boundaries does (Radius, Foreign neighbors).
- The comparison's Settings open from the gear in its head.
- A take whose first cue reads the plot needs a wait for it: under load the figures draw after the page.
