# View data (narrated tutorial)

Video 21 of the notebook series, a tab in depth: what is in your data, and does it look right? This folder rebuilds it with
the skill's kit (`../../kit`). Re-run it after a UI change. When a control moves, fix its selector in `ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 40-look        # re-record a take, then join
```

It starts from the Compare groups video's state A (cells named, no spatial step). Build `../notebook-compare` in the same work
dir first, or link its `snaps`, `home` and `lic`. The demo folder is a copy of that video's: `PLEXORA_DEMO_DIR`
(`/Users/Shared/PlexoraViewing`) and `PV_DATA_ROOT`. No tool is run, so any SCIMAP Pro from 0.1.31 does. Port 8806.

## Story

One image, CRC_29, is far brighter for Ki67 than the rest. A bad stain, or real? Each tab adds a piece: how many cells are
positive, how far the values stand apart, and where in the tissue the bright cells are. It is a tumor that divides a lot.

| Take | Chapter | What happens | Voice |
|---|---|---|---|
| 00-intro | (scene) | All 43 images, by cell type, then by Ki67: one stands out. | a01-a03 |
| 10-open | Overview | Read-only; cells, images, markers; cells per image; the labels and who made them. | b01-b03 |
| 20-positive | Abundance | % positive per image for three markers; CRC_29. | c01-c02 |
| 24-compare | Abundance | Split by MMR, Compare groups: a dot a patient, and what five patients allow. | c03-c04 |
| 26-both | Abundance | A combination (CD8a and PD-1); the kinds of plot; saving. | c05-c06 |
| 30-values | Distributions | Log and raw; split by image; By median. | d01-d03 |
| 40-look | Spatial | CRC_29 by cell type, by Ki67, over its image. | e01-e02 |
| 44-select | Spatial, Distributions | The dark corner, selected, against the rest of the image. | e03-e04 |
| 50-file | Data | The file as a map; search; close and open again. | f01-f02 |
| 90-end | (scene) | What to remember, then the logo card. | z01 |

4:36 long. Chapters: 0:00 the question, 0:36 open it, 0:46 Overview, 1:01 the labels, 1:12 Abundance, 1:39 compare groups, 2:08
a combination, 2:30 Distributions, 3:09 Spatial, 3:36 select cells, 4:01 Data, 4:13 kept as you left it, 4:22 to remember.

View data keeps its settings in the browser, per notebook, and each take starts in a new browser: `opened(tab, settings, ready)`
in `ui.js` writes them and opens the sheet off film, as the take before left it. So a take can be recorded on its own.

## Facts on screen

- 204,829 cells, 43 images, 33 patients, 16 markers, 11 cell types. 2,277 cells (CRC_33) to 7,746 (CRC_27) an image.
- Ki67 in CRC_29: 87.4% positive, the next (CRC_26) 61%. Median 7.0, the middle of the images' medians about 5.5.
- CRC_29: 5,921 cells, 79.8% epithelial. Ki67 is a median 7.1 in those and 5.5 to 6 in the other types; in the dark corner
  5.5, against 7.0 in the rest of the image. This is why the stain is called fine: a bad one would be bright everywhere.
- CD8a: 15.3% of a dMMR patient's cells (5 patients) against 5.0% (28 pMMR), adjusted p 0.026 over the three markers shown
  and 0.034 over four panels. Ki67: p 0.20. Five patients is a lead, not an answer.

## Traps found while filming

- The page's animations stand still while a `wait` holds: never wait for something a folding section shows. Give it film time.
- A cursor's target is found when its move starts. Let a list settle after typing before the cursor sets off for a row.
- The Images list draws only the rows in view: search for an image, do not press one far down.
- Every number in Spatial's legend is of the image on screen; colored by a marker, the ramp is the whole data's.
- Never edit the checkout's Python or JavaScript while takes record: each take loads the page from it.
