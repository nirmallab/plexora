# Regions of interest (two-part tutorial)

This folder has everything needed to rebuild the narrated ROI video from nothing, using the skill's kit
(`../../kit`). Re-run it after a UI change. When a control moves, fix its selector in
`ui.js` or in the take's storyboard and render again.

```bash
PLEXORA_DEMO_ORION=<Orion tutorial bundle> QUPATH=<QuPath executable> \
PLEXORA_PYTHON=<plexora env python> PLEXORA_SEGMENT_MODEL_DIR=<magic select model folder> \
  bash build.sh <work dir>              # draft (DSF 1)
  bash build.sh <work dir> --final      # DSF 3
  bash build.sh <work dir> --no-data    # keep the demo folder as it is
  bash build.sh <work dir> --scenes-only
  bash build.sh <work dir> --final --apps-only --no-data   # app takes only; scenes kept
  bash build.sh <work dir> --final --from 120-extend       # resume a stopped build at a take
```

Output in the work dir:
- `Plexora-ROIs-1080p.mp4`, the whole video.
- `Plexora-ROIs-Part1-*` and `Plexora-ROIs-Part2-*`, each part on its own.
- For each of these, a `-720p.mp4` send copy and a `.vtt` of the narration.

The scratch server runs on port 8794 (`PV_PORT`). The demo folder the app reads is
`/Users/Shared/PlexoraROI` (`PLEXORA_DEMO_DIR`). The data root the app writes is
`/Users/Shared/PlexoraProjects` (`PV_DATA_ROOT`) and is emptied on every build.
Map to cells prints that path on screen, so the default path must not name a user.

## Story

Part 1, Draw ROIs (4 chapters in the corner label):

| Take | Chapter | What happens | Voice |
|---|---|---|---|
| 00-part1 | (scene) | Sample_01 with the two regions QuPath exported and one gland; the cells inside each light up; a count of cells per region | a01-a03 |
| 10-open | 1 Open the tool | Tools -> ROI (or ⌘D); the first-open dialog answered with Continue; the panel and the draw bar | b01-b03 |
| 20-categories | 2 Categories | Tumour and Lymphoid typed into the category box; a click on Tumour makes it the one drawn into | c01-c03 |
| 30-shapes | 3 Draw | R: a rectangle round a gland; P: a polygon closed with Enter; Lymphoid picked; F: freehand round the immune band | d01-d04 |
| 40-edit | 4 Edit and save | V; move; drag a corner; double-click to rename (Gland edge); Lock from the row menu; ⌘Z; Done | e01-e06 |

Part 2, Magic select, import, export (5 chapters):

| Take | Chapter | What happens | Voice |
|---|---|---|---|
| 100-part2 | (scene) | title and chips | k01-k02 |
| 110-magic | 1 Magic select | Pan-CK red; E; Box round a gland makes Glands 1 (Add); Click on a gland lumen in a wider view | l01-l04 |
| 120-extend | 2 Extend and subtract | E; Glands 1 selected; Extend + Box joins the gland above; Subtract + Lasso takes a lobe away; Shift swaps the two; Done | m01-m04 |
| 130-export | 3 Export | Export downloads `<project>_rois.geojson` (the download itself is not on screen) | n01 |
| 140-qupath | 4 Import from QuPath | `Sample_01_QuPath.geojson` given to Import; the dialog says how many land; Import; QuPath's classes arrive as categories | o01-o03 |
| 150-cells | 5 Label the cells | Map to cells; the preview (cells per region, the columns `rois_category` and `rois_name`); Write to file | p01-p02 |
| 190-end | (scene) | "Draw by hand, let magic select trace, / or bring regions in from other tools." -> logo card | z01 |

## Data

- `Sample_01` is the Orion CRC crop C34 (tumour glands beside an immune band). The
  image, mask and cell table come from the bundle (`build_demo_data.sh`).
- `Sample_01_QuPath.geojson` is written by QuPath itself. `build_demo_data.sh` runs QuPath
  0.7's command line on the same image with `qupath/make_rois.groovy`, which places
  two annotations and calls `exportAllObjectsToGeoJson`:
  - "Tumour core", class Tumor: 89 vertices traced round Pan-CK+ cells.
  - "Immune aggregate", class Immune: 65 vertices round CD45-dense cells.
  QuPath's Groovy has no JSON parser, so the coordinates are written into the script.
- `scenes/make_assets.py` writes the opening scene's tissue picture and its regions:
  the two QuPath regions plus the gland nearest (1760, 890). It also writes the cell
  counts: 1,023, 443 and 21.
- Magic select fields (image px):
  - The Box is drawn round (1680, 772)-(1842, 1006).
  - The Click is at the lumen (1187, 511), seen in a view about 1,150 px wide.
  - Extend's Box is at (1740, 615)-(1926, 800).
  - Subtract's Lasso goes round (1690-1848, 900-1004).

## State between takes

The app takes always run in order on one fresh server and a freshly made project, and
each one starts from what the take before it drew. `prep.mjs` does what no take films:
- `open` and `attach` set up the project.
- `warm` loads the tiles.
- `magic <folder>` loads magic select's model once: it makes a box in a throw-away
  category, then ⌘Z.

## UI the takes use

| Thing | Selector |
|---|---|
| ROI panel | `#roi_panel_section`; category box `#roi_category_name`; list `#roi_category_list` |
| List rows | `.roi-cat` and `.roi-item`; each has `.roi-row-label`, `.roi-row-more`, `.roi-row-lock`, `.roi-cat-chevron` (`UI.row(kind, name)`) |
| Draw tools | `#roi_tool_{select,polygon,freehand,rectangle,magic}`; keys V P F R E; Done `.plx-draw-bar-done` |
| Magic tools | `.plx-draw-bar-mode[data-magic-tool=click\|box\|lasso\|polygon\|paint]` |
| Magic modes | `.plx-magic-mode.is-new` (Add), `.is-add` (Extend), `.is-remove` (Subtract), in `.plx-magic-modes` |
| Row menu | `.roi-menu-item`: Rename, Lock, Hide, Move to "X", Delete (`UI.menuItem`) |
| Rename | a double-click on a label opens `input.roi-input.roi-rename` |
| Import / export | `#roi_import_button` -> `#roi_import_file`; `#roi_export_button`; Map to cells `#roi_map_to_cells` |
| Import dialog | "Import from QuPath": `.roi-import-field`, `.roi-import-number`, `.roi-import-note`; Cancel / Import (`UI.dialogBtn`) |

## Traps (each one cost a draft)

- **Empty categories are not saved.** A category with no ROI is a ghost and is gone
  after a reload. Take 30 reloads the page, so its setup makes Tumour and Lymphoid
  again before drawing. Take 110 makes Glands the same way.
- **Categories load folded.** After a reload, unfold them (`.roi-cat-chevron`) before
  pointing at an ROI's row.
- **Magic select segments what is displayed.** It needs the stain that marks the
  structure on screen; on Hoechst alone it answers "Nothing found there".
  - Click wants the whole structure in view, or it says "Part of it runs off the
    screen". At the 760 px gland view, every click either picked a strip of stroma or
    ran off the screen.
  - Box is the reliable first demo.
- **Subtract takes the whole object a Click or Box marks.** Lasso keeps only the part
  inside the loop. Up to 0.0.73, Paint in Subtract also took the whole object, which
  left "nothing of the outline". From 0.0.74, Paint in Subtract erases only what the
  brush covered, so the video could show either tool.
- **Keep every drag inside the image view.** A drag that starts under the navbar or the
  draw bar never reaches the viewer, and nothing says so.
- **Arm magic select on camera.** Take 120 presses E itself. A setup that clicks the
  tool after the reload left it disarmed, and Extend did nothing.
- **Colour.** In Part 1, Pan-CK is green and dimmer (`PANCK_G`). Red at [300, 4500]
  was far too hot in the whole-field views. Category colours follow the list's order,
  and Undefined takes the first (red). So Tumour is blue, Lymphoid green and Glands
  amber. Red Pan-CK is kept for magic select (110 and 120), where amber reads over it.
- **Lymphoid, not Immune.** QuPath's "Immune" class arrives as its own category in
  take 140.
- **A file picker cannot be filmed.** Import gets its file through the kit's `files`
  cue on `#roi_import_file`.
- **The data root path is on screen** in Map to cells. Keep it free of user names.
