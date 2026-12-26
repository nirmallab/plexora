# Spatial distance (narrated tutorial)

Video 11 of the notebook series, a tool in depth: what the distance to the nearest cell is, why near can just mean many,
every view and its options, how to read each, whether a pair holds from image to image, the lines on the tissue, and how
to compare distances between two groups and three. This folder rebuilds it with the skill's kit (`../../kit`). Re-run it
after a UI change. When a control moves, fix its selector in `ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 42-tissue      # re-record a take, then join
```

It starts from the Compare groups video: its demo folder (`PLEXORA_DEMO_DIR`, `/Users/Shared/PlexoraCompare`) and its
state A (cells named, no spatial step). Build `../notebook-compare` in the same work dir first, or link its `snaps`,
`home` and `lic`. Needs a SCIMAP Pro after 0.1.47 (`pl.spatialDistance(kind="images")`, the test across patients on the
chance matrix, a split side by side) and a Plexora with the same views. Port 8797 unless `PV_PORT` says otherwise.

Length 8:52. Chapters: 1:36 run it, 2:20 against chance, 3:57 how far, 4:46 does it hold, 5:16 on the tissue, 6:00
between groups, 7:49 what you can say.

## Story

Near can just mean many. Compare with chance. Look at every patient.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | One CD8 T cell and its nearest tumor cell; the way back is shorter; macrophages are near because they are many; the names shuffled. | a01-a08 | |
| 10-run | 1 Run it | Cell labels, Summary, Shuffles, Count each patient. | b01-b04 | A |
| 20-chance | 2 Against chance | Row to column, the colors, the diagonal as a check. | c01-c02 | D1 |
| 22-tumor | 2 | The epithelial column, a quiet red, gray squares, what the shuffle cannot know. | c03-c06 | D1 |
| 24-size | 2 | Many types: From and To, Clustered. | c07 | D1 |
| 30-matrix, 32-spread | 3 How far | Matrix in pixels; Distribution from CD8 T cells, split by MMR. | d01-d03 | D1 |
| 40-byimage, 41-group | 4 Does it hold? | One row over 43 images; grouped by MMR; As measured. | e01-e03 | D1 |
| 42-tissue, 44-other | 5 On the tissue | CRC_34, far from the tumor; CRC_23, among the tumor cells. | e04-e07 | D1 |
| 60-add | 6 Between groups | A spatial result, MMR, ten pairs named first. | g01-g02 | D1 |
| 64-measured, 66-chance | 6 | As measured three pass; Against chance none does. | g03-g07 | D2, D3 |
| 68-three | 6 | Three groups: By group, Pairs of groups. | g08 | D4 |
| 72-loo | 7 What you can say | Leave one out. | h01 | D2 |
| 75-claim | 7 (scene) | What may be said, and what may not. | h02-h03 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`states.sh` makes D1 to D4 from A through the app's own steps; `snap.sh` saves and loads them.

## Facts on screen

- 33 patients, 43 images, 204,829 cells, 11 types, 121 directed pairs; 87 differ from chance (adjusted p < 0.05). The
  images are 0.325 µm a pixel.
- To the nearest epithelial cell: CD4 T cells 4.7x the chance distance, CD8 T cells 3.7x, in 43 of 43 images and 33 of
  33 patients. CD4 T cell to Treg 0.76x, closer in 36 of 39 images. Endothelial with itself 0.30x.
- 20 shuffles against 200: 87 against 86 pairs pass, 18 s against 150 s.
- 34,082 macrophages, 2,525 B cells.
- The intro's cell is in CRC_34: 69 µm to the tumor, 20 µm back; median of its CD8 T cells 75 µm, 8 µm when shuffled;
  1,404 macrophages and 201 B cells, about 9 and 24 µm away.
- CRC_34: 687 CD8 T cells, median 232 px to the tumor (9.5x chance). CRC_23: 544, median 22 px (1.1x). Both dMMR.
- dMMR (5 patients) against pMMR (28), ten pairs named first. As measured, epithelial to macrophage, T cell and CD8 T
  cell pass (adjusted p 0.034, 0.037, 0.037). Against chance none does: to macrophage 0.68x, 0.11; to CD8 T cell 0.98.
- CD8 T cells in an image, median: 320 in dMMR, 90 in pMMR. Macrophages: 589 and 673.
- Three groups (dMMR 5; pMMR without recurrence 5; with recurrence 23): no pair passes; the lowest adjusted p is 0.21.

## Finding, lead, trap

- Finding: T cells are farther from the tumor than chance in every patient. It is about tissue structure as well: the
  shuffle breaks up tumor nests, so everything outside a nest reads as far.
- Lead: macrophages closer to tumor cells in dMMR against chance (0.68x, adjusted p 0.11).
- Trap: CD8 T cells closer to the tumor in dMMR as measured. There are more of them; against chance it is gone.

## Traps found while filming

- The run button is named by the step ("Measure distances"), not "Run cell". A `tap` on a target that is not there only
  logs `no element`; the next `wait` then hangs for its whole `max`.
- "Image overlay" and "As measured" are on the page twice when a compared step is open: `UI.view` takes the last visible.
- The views' sidebar opens one section at a time: From and To (Data) close when Display opens.
- A From list keeps one type through the "Only" of its line, shown on hover (`UI.only`).
- Pages need long waits when other renders share the machine: `wait` cues hold up to a minute or more, off film.
- Figures are cached by version. After a change in SCIMAP Pro's drawing load the state again before filming.
