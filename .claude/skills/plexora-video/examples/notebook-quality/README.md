# Notebook quality control (narrated tutorial): "Check quality"

Video 3 of the notebook series (1 is `../notebook-tour`, 2 is `../notebook-data`). This folder rebuilds
it from nothing with the skill's kit (`../../kit`). Re-run it after a UI change. When a control moves,
fix its selector in `ui.js` or in the take's storyboard.

```bash
PLEXORA_DEMO_TABLES=<folder with the five samples' cell tables> \
PLEXORA_DEMO_IMAGE=<Sample 5's image> PLEXORA_DEMO_MASK=<Sample 5's mask> \
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only         # or --apps-only
  bash build.sh <work dir> --from 52-fold        # app takes from one on, on the current server
  bash build.sh <work dir> --only 66-edge        # re-record on the current server, then join
```

The output goes in the work dir: `Plexora-Notebook-Quality-1080p.mp4`, a `-720p.mp4` send copy, and a
`.vtt` of the narration.

- Folds and bright artifacts needs SCIMAP Pro 6cb3263 or later. Until a release has it, point
  `PV_SCIMAPPRO` at a checkout.
- The scratch server is on port 8791 (`PV_PORT`), HOME is `<work>/home`, and the licences are a copy in
  `<work>/lic` (`serve.sh`; SKILL.md section 6). A full build empties the data root and HOME.
- The demo folder is `/Users/Shared/PlexoraQuality` (`PLEXORA_DEMO_DIR`, made by `build_demo_data.sh`):
  `Skin/Sample_1..5.csv` (copies) and Sample 5's image and mask (copy-on-write clones, so 66 GB takes no
  space on APFS). Only the names "Sample 1" to "Sample 5" may be shown.
- The data root is `/Users/Shared/PlexoraQualityProjects` (`PV_DATA_ROOT`).

## Story

The point is which settings may need you, how to read a result, and how to choose. The rule said twice:
a check that would leave out a lot of cells deserves a look first.

| Take | Chapter | What happens | Voice |
|---|---|---|---|
| 00-intro | (scene) | Title; real cells beside an empty outline, a fold, and tissue gone by cycle 2. | a01-a03 |
| 10-settings | 1 Settings | Check quality added from the tool list; the radius. | b01-b02 |
| 12-radius | 1 (scene) | A real field: 30 px, then 48 px, with the measured share of isolated cells. | r01-r02 |
| 14-run | 1, 2 Read the results | Strictness, the checks, the run (cut), the card's percentages, Review. | b03-b09 |
| 30-cycles-idea | 3 Cells and cycles (scene) | The same place in both cycles; the cells x markers table and its two ways out. | c01-c03 |
| 32-cycles | 3 | The three choices compared, where the cells were lost, the decision. | c04-c08 |
| 40-size | 4 Cell size | The cut-off dragged and put back, Look at the cells, Exclude. | d01-d06 |
| 50-panel | 5 Folds and artifacts (scene) | T cells against a fold, marker by marker; the share of the panel that is bright. | e01-e03 |
| 52-fold | 5 | The fold on the image, Exclude; a dense T-cell patch with none flagged. | e04-e06 |
| 54-bright, 55-pair, 56-keep | 5 | Bright in every marker: an artifact and a healthy gland; Keep; saturated cells. | e07-e10 |
| 60-isolated | 6 Position and edges | Isolated immune cells in loose tissue, Keep; crowded, Keep. | f01-f02 |
| 64-edge-idea | 6 (scene) | An edge that glows and one that does not. | f03-f05 |
| 66-edge | 6 | Exclude, Refine (keep it in some images), fragments. | f06-f07 |
| 70-summary | 7 Apply | The summary, cells kept per image, Apply (real). | g01-g05 |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 |

## Facts on screen

All from the app's own run (radius 48 px, Standard): 432,855 cells, five samples, 35 markers (17 in
cycle 1, 18 in cycle 2). Lost by cycle 2: 62,923 (14.5%; 40% of Sample 1, 42% of Sample 2). Too large
2,685, folds 574, bright in every marker 972, saturated 0, isolated 26,234, edge 12,594, fragments 87.
With the decisions filmed, 358,971 cells (82.9%) pass. The radius scene's shares are the share of all
cells with no neighbor within each radius (30 px 22.9%, 48 px 6.1%); the usual gap is 24 px.

## State between takes

Every app take is set up on its own: `before()` in `build.sh` has `prep.mjs review` write exactly the
decisions the takes before it made, so any take can be filmed again. 10 needs no Check quality step, 14
needs one added and not run (it runs it), and 70 presses Apply for real, so a take filmed after it
starts from a review that was applied. `openReview()` in `ui.js` opens the review at a finding with the
map's image and channels already set.

## Traps found while filming

- `pp.cycleRetention` reads the stains it is given. Run it by hand on a log-scaled matrix and it
  undercounts the loss by half; the app hands it the raw stains.
- "Too large" cells look like lone cells with grown outlines, and are not: a median of 10,230 px against
  726, with a faint nucleus. Exclude is right for these samples.
- An extra Check quality step that has not run collapses the first one and hides its Review button.
- "Look at the cells" and "Refine" are `summary` elements, not buttons.
- The HUD sits bottom left, over y 870-985 and x 28-435; the scenes keep that corner empty.

The shipped final (2026-12-23, 6:01) is one `--final` build, its scenes and app takes rendered side by side
(~50 min, the scenes being the slow half), then `--join-only`. Chapter starts in it: Settings 0:17, Read
the results 1:13, Cells and cycles 1:33, Cell size 2:29, Folds and artifacts 3:09, Position and edges 4:24,
Apply 5:20.
