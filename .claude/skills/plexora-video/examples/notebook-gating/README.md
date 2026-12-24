# Cell types by gating (narrated tutorial)

Video 4 of the notebook series (1 `../notebook-tour`, 2 `../notebook-data`, 3 `../notebook-quality`; 5 is cell
types by clustering). This folder rebuilds it from nothing with the skill's kit (`../../kit`). Re-run it after a
UI change. When a control moves, fix its selector in `ui.js` or in the take's storyboard.

```bash
PLEXORA_DEMO_TABLES=<folder with the five samples' cell tables> \
PLEXORA_DEMO_IMAGE=<Sample 5's image> PLEXORA_DEMO_MASK=<Sample 5's mask> \
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 60-result      # re-record a take, then join
```

The output goes in the work dir: `Plexora-Notebook-Gating-1080p.mp4`, a `-720p.mp4` send copy, and a `.vtt` of
the narration.

- "Combine with their types" needs SCIMAP Pro a53a8da or later. Until a release has it, point `PV_SCIMAPPRO` at a
  checkout.
- The server, the demo folder and the data root are those of `../notebook-quality` (its README).

## Story

The knowledge base is the point: it builds the cell types, says which markers do not go together, and says what
the panel cannot see. Gating is on the image; gating on the data is shown briefly, for the samples with no image.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | One real cell read marker by marker: CD45, CD3, CD4. | a01-a03 | |
| 10-gate | 1 Add the gates | Gate on the data added; Gate on the image pressed. | b01-b02 | A |
| 20-setup | 1 | The viewer's first question: log normalisation. | b03 | A |
| 22-cd3e | 2 Gate on the image | A clear marker: Auto, outlines against stain. | c01-c03 | B |
| 24-cd4 | 2 | A harder one: CD163 says who the faint cells are, the gate comes down. | c04-c08 | B |
| 26-rest | 2 | The rest of the panel, then Done. | c09 | C |
| 30-data | 3 Gate on the data | Done fits the other samples; sample 1's CD45 gate dragged down. | d01-d04 | C |
| 45-kb | 4 The knowledge base (scene) | The graph as it ships, the papers, the setting, what the panel cannot see. | e01-e05 | |
| 50-celltypes | 5 Cell types | Skin, melanoma, the matches, Automatic, a type's rule and paper, the large view, Run. | f01-f08 | D2 |
| 55-conflict | 5 (scene) | A melanoma cell with a T cell's CD3. | g01-g04 | |
| 60-result | 6 Check the result | The heatmap, Check these, the CD11c gate that made it wrong. | h01-h06 | E |
| 64-combine | 6 | The missing types are back; likely calls combined. | h07 | F |
| 80-tissue | 6 | View in tissue. | i01-i03 | G |
| 85-custom | 7 Your own types | Customize, a subtype by its rule, the library. | j01-j03 | G |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

Length 6:45. Chapters start at 0:23 (1), 0:38 (2), 1:54 (3), 2:29 (4), 3:14 (5), 4:45 (6) and 6:12 (7).

## State between takes

`state.sh` makes state A (the notebook as video 3 left it), `states.sh` the rest, each through the app's own
screens; `snap.sh` saves and loads them. So a take that runs something for real can be filmed again.

`snap.sh` also keeps the scratch home's `spatialbridge` record of what each step wrote. Without it, a step loaded
from an earlier state reads "Needs fixing: changed by another notebook".

## Facts on screen

358,971 cells pass video 3's quality step. Sample 5's gates (`gates.json`) are a person's own, set on the image.
The other samples have no image here: their gates are fitted, then corrected from the data where the app or a
two-marker plot says so (`fix.json`, and CD45 in `states.sh`).

The knowledge base's numbers are read from the `biocognia_markers` package as it ships (`scenes/make_assets.py`,
`shipped()`): 911 markers, 146 families, 354 states, 4,505 evidence entries, over 2,400 papers.

## Traps found while filming

- A native range drag dies when the recorder takes its screenshot; `slide()` in `ui.js` carries the handle.
- `biocognia_markers.load()` adds a machine's own markers. Use `shipped()` for numbers and pictures.
- "Each image" is offered only when several images are shown. To show one sample, use the Images menu's "Only".
- The gate step folds while it runs and comes back a few seconds after it says Applied. Wait for its height.
