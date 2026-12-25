# Compare groups (narrated tutorial)

Video 7 of the notebook series, and the first about one tool: Compare groups, from two groups to four, on cell types,
markers and spatial results, with the statistics said plainly. This folder rebuilds it from nothing with the skill's
kit (`../../kit`). Re-run it after a UI change. When a control moves, fix its selector in `ui.js` or in the take.

```bash
PLEXORA_DEMO_ORION=<the Orion tutorial data> PLEXORA_PYTHON=<plexora env python> bash build_demo_data.sh   # once
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 42-group       # re-record a take, then join
```

The output goes in the work dir: `Plexora-Notebook-Compare-1080p.mp4`, a `-720p.mp4` send copy, and a `.vtt` of the
narration. Port 8797, demo folder `/Users/Shared/PlexoraCompare`.

Length 8:48. Chapters: 0:49 two groups, 2:53 markers, 3:26 spatial results, 4:26 three groups, 6:02 four groups,
6:57 other differences, 7:48 can you trust it.

## Story

Count patients. Ask one question first, then the pairs. Then try to break the answer.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | 204,829 cells, 43 pieces, 33 patients; two, three and four groups. | a01-a05 | |
| 10-add | 1 Two groups | Compare groups added: MMR, each patient once, against pMMR. | b01-b04 | N |
| 12-diff | 1 | Differences: a row, its bar, its adjusted p; CD8 T cells. | c01-c04 | C1 |
| 14-sam | 1 | Samples: every patient. Volcano. | c05-c06 | C1 |
| 16-dmmr, 17-pmmr | 1 | CD8 T cells on the tissue, one patient of each group. | c07-c08 | V |
| 20-mark, 22-mres | 2 Markers | The markers' means: CD3e and CD8a come closest. | d01-d02 | C1, C2 |
| 24-mean | 2 (scene) | Seven cells in a hundred: their average, and their count. | d03 | |
| 30-dist, 32-dres | 3 Spatial results | The distances against chance: 121 pairs. | e01-e04 | C2, C3 |
| 34-nbh, 36-nres | 3 | The neighborhoods: eight rows. | e05-e06 | C3, C4 |
| 41-pairs | 4 Three groups (scene) | One test, then the pairs. | f01-f03 | |
| 42-group | 4 | By group, then Pairs of groups for CD8 T cells. | f04-f05 | G1 |
| 44-cd45 | 4 | CD45 in Samples, a bracket for each pair. | f06-f07 | G2 |
| 46-nbh, 48-tissue | 4 | The B cell neighborhood: a near miss, and the tissue. | f08-f09 | G3, VN |
| 50-four | 5 Four groups | Four grades: a convincing climb, p 0.53. | g01-g03 | T1 |
| 54-base, 56-bres | 5 | Against a control. | g04 | T1, T2 |
| 58-views | 5 | No volcano: the heatmap, then the pairs. | g05 | T1 |
| 60-design | 6 Pairs and other differences (scene) | Before and after; the side of the colon. | h01-h03 | |
| 62-strata | 6 | Adjusted for Side: refused, and why. | h04-h05 | C1 |
| 70-loo | 7 Can you trust it? | Leave one out. | i01-i02 | C1 |
| 75-claim | 7 (scene) | How few is too few; what may be said. | i03-i04 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`state.sh` makes state A (33 patients, gated and named), `states.sh` the rest, each through the app's own steps;
`snap.sh` saves and loads them.

## Facts on screen

- The Orion colorectal study: one or two crops for each of 33 patients, 43 crops, 204,829 cells. Ten patients have two.
  5 dMMR, 28 pMMR; of the pMMR, 23 recurred and 5 did not. TIL grade: 9 absent, 13 mild, 8 moderate, 3 marked.
- Cell types by MMR: CD8 T cell 3.6x, adjusted p 0.030, 1 of 11. Markers: none of 16. Distances against chance: none
  of 121. Neighborhoods: none of 8 (0.17).
- Three groups: CD8 T cell and B cell 0.041; CD8 T cell, recurred against dMMR, 0.040. CD45 0.013, recurred against
  not 0.028. The B cell and CD4 T cell neighborhood 0.066.
- Four grades: CD8 T cell medians 1.6, 2.1, 5.2 and 6.9%; adjusted p 0.53.
- Side: dMMR 1 left, 4 right; pMMR 19 left, 9 right. Adjusted for Side is refused.
- The smallest two-sided p of a rank test, three against three: 0.1.
- The before and after values in 60-design are made up, and the scene says "Example data".

## Traps found while filming

- Samples draws a share as a fraction (0.07, shown as 7%): `UI.data` takes the fraction.
- The viewer holds one project at a time: open the images one after another, never side by side.
- View in tissue leaves the page, which ends a take: it is pressed off film (`tissue.mjs`), and the take starts there.
- The settings are under More settings; Advanced is for code.
- The recurrence column of the published tutorial data (1.0.0) is reversed; `demo_data.py` reads the paper's table.
