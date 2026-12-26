# Hotspots (narrated tutorial)

Video 13 of the notebook series, a tool in depth: where a cell type gathers, whether several gather in the same places,
whether that is more than chance, and how to compare it between groups. This folder rebuilds it with the skill's kit
(`../../kit`). Re-run it after a UI change. When a control moves, fix its selector in `ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 30-all         # re-record a take, then join
```

It starts from the Compare groups video: its demo folder (`/Users/Shared/PlexoraCompare`) and its state A (cells named,
no spatial step). Build `../notebook-compare` in the same work dir first, or link its `snaps`, `home` and `lic`. Needs a
SCIMAP Pro after 0.1.47 (`overlap` and `fixed` of `sp.spatialHotspots`). Port 8797.

Length 6:10. Chapters: what a hotspot is 0:12, run it 0:54, one cell type 1:52, all together 2:32, is it chance? 3:01,
every cell type 4:17, between groups 4:39, what you can say 5:34.

## Story

Do T cells, macrophages and blood vessels gather in the same places? T cells and macrophages do. The vessels only seemed to.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | Two tumors with the same number of T cells, scattered and gathered; one circle; the question. | a01-a05 | |
| 10-run | 1 Run it | Advanced analysis, Hotspots, three cell types, Held in place, Radius, Count each, Run. | b01-b06 | A |
| 20-one, 24-patch | 2 One cell type | CD8's own map: hot, cold, neither; patches and lone dots. | c01-c03 | H1 |
| 26-radius | 2 (scene) | The same tumor at 30, 100 and 200 px. | c04 | |
| 30-all, 34-overlay | 3 All together | All on one map, Hot together, on the picture. | d01-d03 | H1 |
| 40-chance | 4 Is it chance? (scene) | One map slid over the other, and the real one. | e01-e02 | |
| 44-samples | 4 | Samples: a dot a patient; By image. | e03 e04 e07 | H1 |
| 46-nohold, 47-held | 4 | Without the tumor held in place, and with; other sizes. | e05-e06 | H0, H1 |
| 50-every, 52-matrix | 5 Every cell type | Cell types left empty; Shared hotspots. | f01-f02 | H1, H2 |
| 60-add, 62-share, 64-chance, 66-three | 6 Between groups | How much is hot, the overlap, three groups. | g01-g04 | H1, C1-C3 |
| 75-claim | 7 What you can say (scene) | What may be said, and what may not. | h01-h02 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`states.sh` makes H0 to H2 (nothing held; the tumor held; every type) and C1 to C3 (share hot by side; overlap by side;
overlap in three groups) from A through the app's own steps; `snap.sh` saves and loads them.

## Facts on screen

- 33 patients, 43 images, 204,829 cells; 0.325 µm a pixel, so 100 px is 33 µm. The run took about 15 s.
- CRC_39: 364 CD8 T cells, 3 in a hotspot. CRC_18: 320, 717 cells in one (any cell in the crowd counts). The circle: 15
  of 35, against 6 in 100. Hot at 30, 100, 200 px: 270, 717, 1,472.
- Tumor held: CD8 T cell with Macrophage 1.7 times more than chance, adjusted p 0.00015; the others do not pass; all
  three together p 0.86, in 4 of 43 images.
- Nothing held: Macrophage with Endothelial passes too (2.1 times, adjusted p 0.0004). Both stay out of the nests.
- Other radii, tumor held: CD8 T cell with Macrophage passes at 60, 100, 150 and 200 px, not at 30; a vessel pair at 60 only.
- Every type: 19 of 55 pairs share more than chance. CD4 with CD8 is the strongest immune pair (3 times).
- Right (13 patients) against Left (20): Endothelial hot 2 points less on the right (-3.3 to -0.68), adjusted p 0.032,
  with 1.8% against 3.4% of the cells endothelial. The overlap: no pair passes. Three groups (5, 5, 23): none passes.

## Traps found while filming

- Never rebase or edit Python in the checkout while takes record: each take restarts the server from it.
- Hotspots is in Advanced analysis, not in the list on the left.
- The map's dots are tiny in a large image: the takes set Point size to 2.2 off film (`mapOf`).
- Choose an image that shows both hot and cold for the first map (CRC_34b): a rare type has almost no blue.
- The map's "3 of 3" counts cells hot for each type on its own; Hot together is a stricter test, so the two differ.
- An overlay's outlines are one screen pixel: at DSF 3 they all but vanish once the video is 1080p, though a draft shows
  them. 34-overlay sets Filled off film.
- A click placed while the tools list still scrolls lands beside its button: let the list stop first (10-run).
- The names beside a Samples plot are tick texts on a numbered axis, not categories: `UI.at` reads both.
- A several-choice field lists its choices in alphabetical order, so 10-run's colors (Endothelial green) are not those of
  the saved states (Macrophage green).
