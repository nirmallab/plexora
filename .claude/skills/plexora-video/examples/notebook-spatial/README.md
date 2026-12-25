# Spatial analysis (narrated tutorial)

Video 6 of the notebook series: distance, interaction and neighborhoods, then the two patient groups compared. This
folder rebuilds it from nothing with the skill's kit (`../../kit`). Re-run it after a UI change. When a control
moves, fix its selector in `ui.js` or in the take's storyboard.

```bash
PLEXORA_DEMO_ORION=<the Orion tutorial bundle> PLEXORA_PYTHON=<plexora env python> bash build_demo_data.sh   # once
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 54-meas        # re-record a take, then join
```

The output goes in the work dir: `Plexora-Notebook-Spatial-1080p.mp4`, a `-720p.mp4` send copy, and a `.vtt` of
the narration. Port 8797, demo folder `/Users/Shared/PlexoraSpatial`.

Length 7:23. Chapters start at 0:55 (distance), 2:28 (interaction), 3:30 (neighborhoods), 4:37 (compare), 6:20 (how sure).

## Story

A measure means little until it is held against chance; the groups are compared patient by patient; a result is a
lead until it is checked on the image and in more patients.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | Two tumors, tumor cells and CD8 T cells. Where are the T cells? | a01-a03 | |
| 05-ask | (scene) | The three measures, then the comparison. | b01-b04 | |
| 10-add | 1 Distance | Spatial distance added and run. | c01-c02 | A |
| 12-chance | 1 (scene) | What chance is: the names shuffled, the cells left in place. | d01-d03 | |
| 15-read | 1 | The heatmap: red closer, blue farther; CD4 T cell to Epithelial. | e01-e02 | D1 |
| 18-over | 1 | Image overlay, CD8 T cell to Epithelial. | e03-e04 | D1 |
| 20-inter | 2 Interaction | Cell-cell interaction, radius 92 px, run. | f01-f02 | D1 |
| 24-iread | 2 | The heatmap: endothelium with itself, CD4 T cells and tumor. | f03-f04 | I1 |
| 26-iover | 2 | Image overlay: links and density. | f05-f06 | I1 |
| 30-nbh | 3 Neighborhoods | Neighborhood detection, ten, run. | g01-g02 | I1 |
| 32-ten | 3 | One neighborhood in three pieces: make it eight. | g03 | N0 |
| 34-eight | 3 | Eight; how many patients each is in; the names used. | g04-g06 | N1 |
| 38-nover | 3 | The neighborhoods on the tissue. | g07 | N2 |
| 50-cmp | 4 Compare the groups | Compare groups: MMR, each patient once, confirmed. | h01-h02 | N2 |
| 52-comp | 4 | The shares: CD8 T cells, then every patient. | h03-h04 | C1 |
| 54-meas | 4 | The distances as measured, then against chance. | h05-h07 | C2 |
| 56-macro | 4 | Tumor to macrophage, patient by patient. | h08 | C3 |
| 57-agree | 4 | The interactions agree. | h09 | C4 |
| 58-nbh | 4 | The neighborhoods compared. | h10 | C5 |
| 60-honest | 5 How sure can we be? (scene) | Many tests, twelve patients, one confounder. | i01-i04 | |
| 70-prof, 72-def | 5 | Tumor to its nearest macrophage in one patient of each group. | j01, j02 | D1 |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`state.sh` makes state A (twelve patients, gated and named), `states.sh` the rest, each through the app's own steps;
`snap.sh` saves and loads them.

## Facts on screen

- Twelve Orion colorectal crops, one per patient, 63,844 cells: 4 dMMR and 8 pMMR (IHC, the paper's Supplementary
  Table 3). Positions are pixels at 0.325 um, so 92 px is 30 um.
- CD4 T cell to Epithelial 4.5x chance; endothelium beside itself 3.9x.
- dMMR against pMMR: CD8 T cell share 7.5x; CD4 T cell neighborhood 4.3x; tumor to macrophage 0.61x against chance;
  tumor next to macrophage 1.8x. All twelve patients have tumor farther from macrophages than chance.
- Tumor to CD4 T cell is shorter in dMMR as measured, and is not among the leading pairs against chance.
- Nothing passes the correction (121 pairs, lowest raw p 0.008, lowest adjusted 0.65), and all four dMMR tumors are
  from the cecum. The film says both.
- Closing images: CRC_40 (pMMR), median tumor to macrophage 42 um; CRC_35 (dMMR), 22 um.

## Traps found while filming

- The last step cannot be scrolled to the top of the page. `scrollTo` (`ui.js`) adds room under it first; without that
  the HUD covers the lower rows.
- A menu's choice ignores a scripted `.click()`: `UI.opt` with `PV.tap` on film, `press` off film.
- Compare groups cannot run until it is confirmed; `"confirmed": true` in its params does that in `states.sh`.
- The against-chance comparison needs a SCIMAP Pro newer than the installed one while it is unreleased (`PV_SCIMAPPRO`).
