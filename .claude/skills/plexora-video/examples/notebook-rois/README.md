# ROIs (narrated tutorial)

Video 22 of the notebook series, a tab in depth: tell the notebook which part of the tissue you mean. This folder rebuilds it
with the skill's kit (`../../kit`). Re-run it after a UI change. When a control moves, fix its selector in `ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 30-magic       # re-record a take, then join
```

It starts from the Compare groups video's state A (cells named, no spatial step). Build `../notebook-compare` in the same work
dir first, or link its `snaps`, `home` and `lic`. The demo folder is a copy of that video's: `PLEXORA_DEMO_DIR`
(`/Users/Shared/PlexoraDrawing`) and `PV_DATA_ROOT`. Magic select needs its model, which the app fetches on first use. Port 8807.

## Story

CRC_27 has the largest share of plain "Immune" cells. Many sit in the hollow middle of glands, the lumen. Draw around the
lumens, leave them out, and look again: the share drops, and it is still the highest.

| Take | Chapter | What happens | Voice |
|---|---|---|---|
| 00-intro | (scene) | CRC_27 as dots, then as tissue; a gland and its lumen. | a01-a03 |
| 10-open | Open | Two ROIs are here from the viewer; color by cell type; click one and read its counts. | b01-b02 |
| 20-draw | Draw | Freehand, name and category; polygon; undo. | c01-c02 |
| 30-magic | Draw | Image overlay, two markers, Magic select; the gland that is left out. | d01, d04, d02, d03 |
| 40-import | Import | A QuPath file (`CRC_27b.geojson`), matched by name, checked on the cells. | e01 |
| 50-choose | Choose and save | Switch image, search, source, a check mark cleared. | f01 |
| 60-save | Choose and save | The column's name, what overlaps become, a real save. | g01-g02 |
| 64-viewer | Choose and save | The same ROIs in the image viewer. | g03 |
| 70-use | Use them | A subset: ROI is none of Lumen. | h01, h04, h05 |
| 80-result | Use them | Cell composition without the lumens. | h02-h03 |
| 90-end | (scene) | What to remember, then the logo card. | z01 |

4:26 long. Chapters: 0:00 the question, 0:32 open, 0:59 draw, 1:29 Magic select, 2:14 import, 2:30 choose, 2:50 save, 3:23 leave a
region out, 3:51 count again, 4:12 to remember.

## States

`V` (made by `prep.mjs` and `seed.py`: two ROIs in CRC_27, drawn in the viewer) starts 10 to 60. Take 60 saves for real and
leaves `R`; 70 makes the subset and leaves `U`; 80 runs from it. `build.sh` loads and saves them. An interrupted 60, 70 or
80 leaves a half-made step behind: load its state again before the next try.

Nothing drawn before 60 is stored, so each of 20 to 60 draws what came before it off film (`drawnAs`, `imported` in `ui.js`).

## Facts on screen

- CRC_27: 7,746 cells, 53.3% Immune, the most of 43 images; next CRC_27b, 44.2%. Lumen 1: 783 cells, 87.5% Immune.
- 10 ROIs on 2 images hold 2,029 cells. Outside every ROI 12,837; 189,963 are on images with no ROI.
- Without the lumens 202,800 cells. CRC_27 is 46.0% Immune, CRC_27b 40.4%, CRC_21 35.6%.
- An ROI changed in the viewer: the step runs again by itself, some 30 s after you are back.

## Traps found while filming

- A cursor's target is found when its move starts. A press right after a list opens needs its move to start after the `wait`.
- The off-film outlines are a hair larger than the filmed ones (`k` in `drawnAs`), so the counts are the same from take to take.
- The marker chips over the picture change only once the channel panel has closed.
- The HUD covers the sheet's Undo button: undo is filmed with the keyboard.
- Never edit the checkout's Python or JavaScript while takes record: each take loads the page from it.
