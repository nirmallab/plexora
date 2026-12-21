# Cell Explorer (narrated tutorial)

This folder has everything needed to rebuild the narrated Cell Explorer video from nothing,
using the skill's kit (`../../kit`). Re-run it after a UI change. When a control moves, fix
its selector in `ui.js` or in the take's storyboard and render again.

```bash
PLEXORA_DEMO_ORION=<Orion tutorial bundle> PLEXORA_PYTHON=<plexora env python> \
  bash build.sh <work dir>              # draft (DSF 1)
  bash build.sh <work dir> --final      # DSF 3
  bash build.sh <work dir> --no-data    # keep the demo folder as it is
  bash build.sh <work dir> --scenes-only
  bash build.sh <work dir> --final --apps-only --no-data   # app takes only; scenes kept
  bash build.sh <work dir> --final --from 60-check         # resume a stopped build at a take
```

Output in the work dir: `Plexora-Cell-Explorer-1080p.mp4`, a `-720p.mp4` send copy and a
`.vtt` of the narration.

The scratch server runs on port 8794 (`PV_PORT`). The demo folder the app reads is
`/Users/Shared/PlexoraCells` (`PLEXORA_DEMO_DIR`). The data root the app writes is
`/Users/Shared/PlexoraProjects` (`PV_DATA_ROOT`) and is emptied on every build.

## Story

Most-used first. Eight chapters in the corner label:

| Take | Chapter | What happens | Voice |
|---|---|---|---|
| 00-intro | (scene) | title; Sample_01's cells painted in by phenotype beside a counting legend; then the CD8 T cells alone | a01-a03 |
| 10-open | 1 Open the tool | Tools -> Cell Explorer (or ⌘E); the first-open dialog (cell id, X, Y) answered with Continue; the cells take phenotype's colours; the legend | b01-b03 |
| 20-column | 2 Choose a column | Overlay column opened and spatialDomains picked; Z twice steps back through leiden to phenotype | c01-c02 |
| 30-display | 3 Cells on the image | close in on the tumour edge; Outlines, Centroids, Filled; the opacity slider down to show the stain, and back | d01-d02 |
| 40-hide | 4 Hide and show | a row click hides Epithelial and brings it back; Hide all; CD8 T cell and Macrophage shown; the filter ("T cell") narrows the list only; Show all | e01-e04 |
| 50-colour | 5 Colours | CD8 T cell's swatch -> White | f01 |
| 60-check | 6 Check a label | only CD8 T cells, as outlines, over CD8a (red) in the field with the most of them; the row toggled off and on | g01-g02 |
| 70-numbers | 7 Numbers | Area: a colour bar, its high end dragged down, Magma from the palette button; leiden, a guess, switched by Treat as -> Numbers | h01-h03 |
| 80-regions | 8 Regions | Overlay ROI opens the ROI tool beside it; resting on Stroma 1 and Tumour 1 shows each one's cells by phenotype; Use as selection | i01-i03 |
| 190-end | (scene) | "Colour by any column, hide what you don't need, / and check every label on the tissue." -> logo card | z01 |

Left out: right-click picking (it draws nothing under a Cell Explorer colouring) and
Embedding (it needs a UMAP from the Single-cell analysis notebook; that video's subject).

## Data

- `Sample_01` is the Orion CRC crop C34: tumour glands at the top right, immune-rich
  stroma below. Image and mask come from the bundle. `make_table.py` writes the cell
  table: C34's own (markers, position, shape) plus `phenotype`, `leiden` and
  `spatialDomains` from the bundle's spatial checkpoint, matched on CellID. Only the
  6,256 labelled cells are kept.
- `regions.geojson` (a Plexora export) holds two regions, Tumour 1 and Stroma 1.
  `prep.mjs rois` imports it just before take 80, so no earlier take shows them.
- `scenes/make_assets.py` writes the opening's tissue picture and every cell's position
  and phenotype, in Cell Explorer's default colours (by position in the legend).
- Fields (image px): the display close-up is (1350, 700), 900 wide; the CD8 check is
  (1500, 1300), 640 wide, the window with the most CD8 T cells (95 in 450 x 450).
- CD8a window [450, 3600] raw: CD8 T cells' mean CD8a is 843, other cells' about 220.

## State between takes

The app takes run in order on one fresh server and a freshly made project, and each
starts from what the take before it left: the colour picked in 50 is the white of 60;
the hidden categories of 60 are shown again by 70's setup. `prep.mjs` does what no take
films:
- `open` and `attach` set up the project; `warm` loads the tiles.
- `rois` answers the ROI tool's first-open dialog and imports `regions.geojson`.

## UI the takes use

`ui.js` names every target:
- Panel: `#cell_explorer_variable button` (Overlay column), `#cell_explorer_legend .cex-row`
  (a category; `.cex-label`, `.channel-color-swatch`), `#cell_explorer_show_all`,
  `#cell_explorer_hide_all`, `#cell_explorer_search_toggle`, `#cell_explorer_footer` (Z/X),
  `#cell_explorer_override` (Treat as), `#cell_explorer_continuous` (the colour bar),
  `#cell_explorer_open_roi`.
- Core: `#cell_mode_<none|centroids|outlines|filled>`, `#cell_layer_opacity`, the colour
  popover's `.color-swatch-option[title=White]`.
- The region card: `.cex-roi-card`, its "Use as selection" button.
