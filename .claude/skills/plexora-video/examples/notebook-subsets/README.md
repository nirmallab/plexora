# Subsets (narrated tutorial)

Video 23 of the notebook series, a tab in depth: look at just the T cells, then just some of them, without copies you lose
track of. This folder rebuilds it with the skill's kit (`../../kit`). Re-run it after a UI change. When a control moves, fix its
selector in `ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 40-map         # re-record a take, then join
```

It starts from the Compare groups video's state A (cells named, no spatial step). Build `../notebook-compare` in the same work
dir first, or link its `snaps`, `home` and `lic`. `states.py` makes the other states from it (S1 to S5, about two minutes each),
so any take can be recorded on its own. The demo folder is a copy of that video's: `PLEXORA_DEMO_DIR`
(`/Users/Shared/PlexoraSubsets`) and `PV_DATA_ROOT`. Port 8808. Any SCIMAP Pro from 0.1.35 does (`tl.subsetTree`).

## Story

One set of cells and a small tree of the groups you care about, instead of a folder of copies. Every percent is of the group
above it: the same CD8 T cells are 36% of the T cells and a thin strip of all cells.

| Take | From | Chapter | What happens | Voice |
|---|---|---|---|---|
| 00-intro | (scene) | | One image's cells copied to file after file; then the same groups as one tree. | a01-a03 |
| 10-open | S1 | The tree | All cells, Passed quality under it, and the label In use. | b01-b02 |
| 20-tcells | S1 | T cells | A group by cell type: four kinds, the map, a name, Done. | c01-c04 |
| 30-pd1 | S2 | One level down | PD-1 by its gate; percent of what; a careful name. | d01-d03 |
| 40-map | S3 | On the tissue | CRC_34b, its image with Pan-CK, a shape round the tumor. | e01-e03 |
| 50-more | S4 | More conditions | A marker range, leaving out, All of and Any of; markers; undo. | f01-f02 |
| 60-tidy | S4 | Tidy up | Rename, duplicate, delete; a group dragged to another parent. | g01 |
| 70-use | S4 | Use a group | The top bar, Cell composition on the T cells and on all cells. | h01-h03 |
| 80-change | S5 | Change a group | T cells without Treg: counted again, out of date, run again. | i01-i03 |
| 90-end | (scene) | | What to remember, then the logo card. | z01 |

5:13 long. Chapters: 0:00 the copies, 0:34 open it, 0:53 T cells, 1:35 PD-1, 1:48 percent of what, 1:59 the name, 2:15
on the tissue, 2:31 the shape, 2:59 conditions, 3:22 markers, undo, 3:34 tidy up, 3:51 use it, 4:12 all cells, 4:26
change it, 4:40 run again, 4:59 to remember.

`opened(node, map)` in `ui.js` opens the tab off film with a group selected, as the take before left it. `tumor.json` is the
shape 40-map draws, read back from the notebook after that take: S4 uses it, so the counts agree. Draw it anew, and both change.

## Facts on screen

- 204,865 cells, 43 images, 33 patients; 36 left out by quality: 204,829.
- T cells 26,215 (CD8 9,335, CD4 8,758, Treg 6,359, T cell 1,763), 13% of Passed quality.
- PD-1 positive by its gate 6,479: 25% of the T cells, 3.2% of all cells. PD-1 is on T cells that were just switched on too,
  so the video does not call them exhausted: PD-1 alone cannot tell.
- CRC_34b: 628 of its 6,745 cells are PD-1 positive T cells, 49 of them inside the shape. A shape belongs to one image, which is
  one patient: a look, not a result. The ROIs video does it for every image.
- Cell composition on the T cells: CD8 35.6% (9,335 of 26,215). On all cells CD8 is 4.6%.
- Without Treg: 19,856 T cells, CD8 47.0%. No cell was added; the total got smaller.

## Traps found while filming

- The notebook's first page after a server start takes up to a minute: `build.sh` asks for it before each take.
- Selecting a group that steps work on opens the warning; `opened()` answers it with Only look, off film.
- The cursor over the small map shows its Opacity bar: rest it on the empty canvas.
- Counts fill in a moment after the tree: wait for the number, not for the card.
- Never edit the checkout's Python or JavaScript while takes record: each take loads the page from it.
- Check a thin line at DSF 3 before the final: the cell outlines were one screen pixel, plain in the draft and nearly gone in
  the final (the app now draws them as wide on a Retina screen as on any other).
