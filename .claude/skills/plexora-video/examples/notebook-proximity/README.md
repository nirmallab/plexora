# Proximity score (narrated tutorial)

Video 16 of the notebook series, a tool in depth: whether three or more cell types share the same spots, whether that is
more than chance, and how to compare it between groups. This folder rebuilds it with the skill's kit (`../../kit`).
Re-run it after a UI change. When a control moves, fix its selector in `ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 52-overlay     # re-record a take, then join
```

It starts from the Compare groups video: its demo folder (`/Users/Shared/PlexoraCompare`) and its state A (cells named,
no spatial step). Build `../notebook-compare` in the same work dir first, or link its `snaps`, `home` and `lic`. Needs a
SCIMAP Pro after 0.1.47 (`fixed` and `radii` of `sp.spatialProximityScore`). Port 8797.

## Story

Do CD8 T cells, macrophages and Tregs share the same spots? They seem to, a lot. Hold the tumor in place, and most of it
is gone: the tumor kept all three out of itself. A little is left, in most patients.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | The question on one tumor; what puts a cell in the zone; the zone; chance; when to use another tool. | a01-a06 | |
| 10-add | 1 Run it | Advanced analysis, Proximity score, labels, three cell types, Radius, run. | b01-b02 | A |
| 20-samples | 2 Against chance | Samples: a dot a patient; the pairs; Against chance, image by image. | c01-c03 | P1 |
| 30-nests | 3 Hold the tumor (scene) | The tumor, and the room it leaves. | d01 | |
| 32-hold, 34-again | 3 | Held in place = Epithelial, run again; what is left, and which pair. | d02-d04 | P1, P2 |
| 40-radius | 4 Other radii | The same test at four radii. | e01 | P2 |
| 50-scores, 52-overlay | 5 On the tissue | How large the zone is; the zone on the image. | f01-f02 | P2 |
| 60-add, 62-two, 64-size, 66-three | 6 Between groups | Against chance, then the size, then three groups. | g01-g04 | P2-P5 |
| 75-claim | 7 What you can say (scene) | What may be said, and what may not. | h01-h02 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

6:09 long. Chapters: 0:00 the question, 0:29 what puts a cell in the zone, 0:47 chance, 1:01 which tool when, 1:23 run it, 1:52
against chance, 2:14 image by image, 2:31 the tumor, 2:46 hold it in place, 3:18 the pairs, 3:30 other radii, 3:49 how large the
zone is, 4:04 on the tissue, 4:24 between groups, 5:04 the size, 5:20 three groups, 5:34 what you can say, 5:56 to remember.

## State between takes

`states.sh` makes P1 (nothing held), P2 (the tumor held, version 2) and P3 to P6 (against chance and size, by MMR and by
Group) from A through the app's own steps; `snap.sh` saves and loads them. `states.sh <work dir> compare` makes P3 to P6 only.

## Facts on screen

- 33 patients, 43 images, 204,829 cells; 0.325 µm a pixel, so 60 px is about 20 µm. 29 patients hold enough (20 cells) of
  each type to be tested for all three.
- Nothing held: 2.32 times chance, 29 of 29 patients above. Pairs: CD8 with Treg 1.65, Macrophage with Treg 1.41, CD8
  with Macrophage 1.32. Against chance: 39 of 39 images above the line.
- Tumor held: 1.11 times, 26 of 29 patients, adjusted p 3.7e-7. CD8 with Treg 1.10; Macrophage with Treg 1.02; CD8 with
  Macrophage 1.01 (adjusted p 0.041).
- Radii 30, 60, 90, 120 px, tumor held: 1.20, 1.11, 1.07, 1.05 times; each passes.
- The zone: a median 8.6% of an image's cells, 0.0% to 45.4%.
- dMMR (5 patients) against pMMR (24 tested): all three 0.88 times (96% interval 0.73 to 0.97), adjusted p 0.022; no pair
  passes. The size: 6.5 points larger in dMMR, adjusted p 0.13, with 5.2 points more CD8 T cells. Three groups: adjusted
  p 0.018, between the same 5 patients and the 19 pMMR who recurred.
- The intro's tumor is CRC_04: 1,800 cells in the window, 425 (24%) in the zone.

## Traps found while filming

- Never rebase or edit Python in the checkout while takes record: each take restarts the server from it.
- Against chance is not a shuffle of labels: a shuffle scatters clumps, and every pair then reads as less than chance.
  Chance keeps how many cells each type reaches in the image.
- Compare groups offers two results of one step: its size, and "the zone, against chance". The size follows how many of the
  cells there are.
- An overlay's outlines are one screen pixel and all but vanish at DSF 3: `zoneOn` sets Filled off film.
- The narration's times come from the pauses in the voice; a new voice moves them.
