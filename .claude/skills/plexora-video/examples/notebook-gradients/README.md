# Distance gradients (narrated tutorial)

A tool of the Single-cell analysis notebook, in depth: how each marker changes with distance from a structure, in all
cells and inside each cell type, whether the patients agree, what can fool it (light, the mix of cells, the shape of the
curve), the image under it, and how to compare a trend between two groups and three. This folder rebuilds it with the
skill's kit (`../../kit`). Re-run it after a UI change. When a control moves, fix its selector in `ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 52-tissue      # re-record a take, then join
```

It starts from the Compare groups video: its demo folder (`PLEXORA_DEMO_DIR`, `/Users/Shared/PlexoraCompare`) and its
state A (cells named, no spatial step). Build `../notebook-compare` in the same work dir first, or link its `snaps`,
`home` and `lic`. Needs a SCIMAP Pro after 0.1.47 (`sp.spatialGradients(groupBy, binBy, minDistance)`, the distances of
the reference, `tl.summarizeSamples` across patients) and a Plexora with the step's own views (gradientfigs.py). On 0.1.47
the step runs with its earlier views only. Port 8797 unless `PV_PORT` says otherwise. On a busy machine
`PV_WAIT_SCALE=6` lengthens every wait.

Length 7:21. Chapters: 0:00 intro, 1:19 Run it, 2:20 Every trend, 3:00 One marker, 3:34 Three traps, 4:56 On the tissue,
5:36 Between groups, 6:45 What you can say.

## Story

Look inside one type of cell. Check that it isn't light. Count patients, not cells.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | One image: walk outward from the tumor, a distance for every cell, PD-L1 in macrophages, the trend, every patient. | a01-a07 | |
| 10-run | 1 Run it | Measure from, Structure, Markers, Cell types, Farthest and Nearest distance. | b01-b05 | A |
| 20-trends | 2 Every trend | Red near, blue far, gray, the outlines; PD-L1, PD-1, CD163. | c01-c03 | G1 |
| 30-line, 32-patients | 3 One marker | A square to its curve, how large the change is; a bar for each patient. | d01-d03 | G1 |
| 40-light, 42-tumor, 43-nearest | 4 Three traps | Light: Pan-CK red everywhere; the diamond; Nearest distance. | e01-e03 | G1 |
| 44-mix, 46-cells | 4 | The mix: FOXP3 over all cells and inside Tregs; which cells are there at each distance. | e04-e05 | G1 |
| 48-shape | 4 | The shape: up, then down, and a trend near zero. | e06 | G1 |
| 50-image, 52-tissue | 5 On the tissue | CRC_16: macrophages by PD-L1 over the stain, then by distance. | f01-f04 | G1 |
| 60-look, 62-add | 6 Between groups | A line for each group; Compare groups with the trend named first. | g01-g02 | G1 |
| 64-mmr, 66-side, 68-three | 6 | Repair status, side of the bowel, three groups. | g03-g05 | G2, G3, G4 |
| 75-claim | 7 (scene) | What may be said, and what may not. | h01-h02 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`states.sh` makes G1 to G4 from A through the app's own steps; `snap.sh` saves and loads them.

## Facts on screen

- 33 patients, 43 images, 204,829 cells, 16 markers, 11 types. From the nearest epithelial cell, up to 300 px (97.5 µm):
  176 trends, 92 hold across patients (adjusted p < 0.05).
- PD-L1 in macrophages: falls in 24 of 33 patients, median trend -0.08, adjusted p 0.009. The median curve is about 13%
  brighter beside the tumor than at the far end. Epithelial cells carry less of it than the macrophages beside them
  (median patient), though not in every image.
- PD-1 in CD4 T cells -0.09 (adjusted p 0.003). CD163 in macrophages +0.08, 27 of 33 patients, adjusted p 0.0002.
- Pan-CK in macrophages -0.68, 33 of 33: light. With Nearest distance 30 px it is still -0.59, and PD-L1 -0.07 (0.042).
- FOXP3 over all cells rises (+0.05); in regulatory T cells it falls (-0.08, 24 of 28 patients, 0.0003). They are 2.5% of
  the cells beside the tumor and about 6% at 150 to 240 px.
- PD-L1 in CD8 T cells: the median trend is 0.04 and p is 0.98; the curve goes up, then drifts down.
- The intro's image is CRC_16: 625 macrophages within 300 px, trend -0.65, the strongest of the 43. Its tumor cells are as
  bright in PD-L1 as its macrophages, so some of it can be light, and the video says so. The trend is as steep around the
  small patches of tumor at the right (-0.62 in the 183 macrophages there), so it is not a stain that fades left to right.
- PD-L1 in macrophages by repair status: median -0.25 in dMMR (5 patients), -0.06 in pMMR (28), adjusted p 0.083. Without
  patient P33 p is 0.007, without P16 0.25. Left (20) against right (13): 0.52. Three groups: 0.070; each pair at least 0.18.

## Finding, lead, trap

- Finding: PD-L1 in macrophages is higher near the tumor; small, but most patients agree.
- Lead: steeper in dMMR.
- Traps: Pan-CK in T cells (light), FOXP3 over all cells (the mix), a curve that goes up and down (no trend).

## Traps found while filming

- A field of a step on a subset ("Passed quality") offered no labels of a column made there: Structure said "Nothing to
  choose yet". Fixed in the app; a state made through `prep.mjs params` does not show this, the filmed form does.
- The views' sidebar shows a step only once its plot is drawn; under load that takes a minute (`sidebar_`, `show`).
- A done step keeps its last view and choices: every take opens its own view off film (`show` in ui.js).
- A square's menu has the same words as the sidebar's views ("Against distance"): `UI.menu` takes the last match, the menu.
- Figures are cached by version. After a change in how a plot is drawn, bump `FIGURE_VERSION` before filming.
