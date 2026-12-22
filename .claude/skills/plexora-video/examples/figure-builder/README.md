# Figure Builder (narrated tutorial)

This folder has everything needed to rebuild the narrated Figure Builder video from
nothing, using the skill's kit (`../../kit`). Re-run it after a UI change. When a control
moves, fix its selector in `ui.js` or in the take's storyboard and render again.

```bash
PLEXORA_DEMO_ORION=<Orion tutorial bundle> PLEXORA_PYTHON=<plexora env python> \
  bash build.sh <work dir>              # draft (DSF 1)
  bash build.sh <work dir> --final      # DSF 3
  bash build.sh <work dir> --no-data    # keep the demo folder as it is
  bash build.sh <work dir> --scenes-only
  bash build.sh <work dir> --final --from 60-label         # resume a stopped build at a take
```

Output in the work dir: `Plexora-Figure-Builder-1080p.mp4`, a `-720p.mp4` send copy and
a `.vtt` of the narration.

The scratch server runs on port 8794 (`PV_PORT`). The demo folder the app reads is
`/Users/Shared/PlexoraFigures` (`PLEXORA_DEMO_DIR`). The data root the app writes is
`/Users/Shared/PlexoraProjects` (`PV_DATA_ROOT`) and is emptied on every build.

## Story

One sample, one figure: "Figure 2", CD8 T cells at the tumour edge. A user's order: take
pictures while looking, then build the page, label it, export it.

| Take | Chapter | What happens | Voice |
|---|---|---|---|
| 00-intro | (scene) | title; four frames drawn on the tissue fly onto an A4 page, which labels itself; the four steps | a01-a03 |
| 10-capture | Capture | Tools -> Figure Builder; the dock; C, a frame dragged around the whole tissue, S; the strip | b01-b03 |
| 20-fields | Capture | close in on the tumour edge; C, a square frame, S; C again, the same frame dragged onto the stroma, S | c01-c02 |
| 30-again | Capture | capture 2 clicked in the strip goes back to it (and arms capture mode; Esc leaves it); onto the CD8 T cells at the edge, C (the frame opens centred, the last size), S; Figure Canvas -> Create new figure (a soft route, so no cut) | d01-d04 |
| 50-arrange | Arrange | the title typed; all four assets added; ⌘A, Layouts -> Top + 3: A on top, B-D below | e01-e03 |
| 60-label | Label | label size 14 pt typed first; Channel labels -> Channels -> + on all panels; Scale bars -> 50 µm on all | f01-f02 |
| 70-annotate | Label | a click on the empty canvas clears the selection; an arrow on panel A, clicked (a drawn object is not selected) and set to 2 pt; a box framing the cells it points to, its top edge clicked, 2 pt; a heading under B-D | g01, g03, g02 |
| 72-adjust | Adjust | ⌘-click selects panel D alone; Quick Edit: Add channel -> CD68, its contrast; Done; Rendering -> Copy, ⌘A, Rendering -> Apply | j01-j04 |
| 74-open | Overlays | ⌘-click panel C; Open Viewer pressed (shown, not sent: it reloads the page) | k01 |
| 75-viewer | Overlays | the viewer editing panel C (outline + dock); ⌘E Cell Explorer (phenotype); Cells -> Outlines; Update panel | k02-k04 |
| 76-back | Overlays | the canvas: panel C now drawn with its cell types | k05 |
| 80-export | Export | P previews the page; Export: PDF, 300 DPI, provenance; rendered; Download | h01-h03 |
| 90-result | (scene) | the page the app exported for this figure, then a zoom to 1:1 in panel C (the tumour edge) | i01 |
| 190-end | (scene) | "Capture, arrange, label, export." -> logo card | z01 |

Left out: bookmarks (M) and the Layers tab. The overlay goes on after Quick Edit and Apply
rendering, because those redraw a panel's preview from its channels only. The exporter
draws cell overlays (Cell Explorer's colours, outlines/filled/centroids) since 0cfaa99c,
so the result scene shows panel C's cell types.

## Data

- `Sample_01` is the Orion CRC crop C34 (2065 x 2065 px, 0.325 µm/px): tumour glands at
  the top right, immune-rich stroma below. Image and mask come from the bundle;
  `make_table.py` writes the cell table (used to pick the fields).
- Look: Hoechst `#3a5596` [2000, 14000], Pan-CK `#2ee86b` [600, 7000], CD8a `#ff2b2b`
  [450, 3600] (raw units).
- Fields (image px, `ui.js FIELDS`): tumour edge [1460, 820, 560] (177 epithelial and 63
  CD8 T cells); stroma [1140, 1140, 560]; the last capture is centred on (1800, 1190), where a 320 px
  window holds 21 CD8 T cells beside 56 epithelial; C there opens the frame at the last
  capture's size (560 px), so the view is kept wide enough to hold it. The capture ticked when the figure is made (the close-up) becomes panel A;
  the others follow as B-D.
- `scenes/make_assets.py` writes the opening's tissue picture (the same three channels).
  `prep.mjs page` writes `page.png` and `page.js` from the app's own export of the figure
  take 30 made, so the result scene shows the real output.

## State between takes

The app takes run in order on one fresh server: captures 1-3 (takes 10, 20), capture 4
and the figure (30), which takes 50-80 open by id (`@FIG@`, from `prep.mjs figure`).
Captures live on the server, so they survive the route to the canvas. `prep.mjs` does
what no take films:
- `open` and `attach` set up the project; `warm` loads the tiles.
- `cex` opens Cell Explorer once and clicks Continue on its one-time setup dialog, so take
  75 goes straight to the overlay.
- `pending <fig> C` prints the note the canvas leaves in sessionStorage for Open Viewer;
  `build.sh` passes it as `PV_PENDING` and `stubs.mjs` sets it before the app boots, so
  take 75 starts in the viewer's edit mode without the reload. Take 75 stubs
  `PlexoraRouter.go` (Update panel's trip back); take 76 opens the canvas.
- `figure` and `page` find the figure and export its page for the result scene.

## UI the takes use

`ui.js` names every target:
- Viewer: the Tools menu, `.fb-dock`, the strip `[data-guide=figure_builder.captures]`
  (`.fb-strip-item`), the Figure Canvas button and "Create new figure"; keys C (arm) and
  S (shoot); Esc leaves capture mode.
- Canvas: `#fb_title`, `#fb_tab_assets`, the bin's `button[data-role=all]`, `.fb-bin-card`,
  `#fb_menu_layouts` (`.fb-layout-tile[data-act="layout:top3"]`), `#fb_menu_annotate`
  (`.fb-menu-item[data-act="line:arrow" | "text:heading"]`), the inspector's
  `button.fb-io-headbtn` sections, `#fb_image_new_label`, `[data-act=add_label]`,
  `input[aria-label='Scale bar length']`, `#fb_preview`, and the export dialog
  (`#fb_export_format`, `#fb_export_dpi`, `#fb_export_start`, `#fb_export_download`).
- Key presses that matter show a keycap (`key(t, k, cap)` in `ui.js`, kit `pv.js`).

## Traps

- A click on a panel selects its whole layout group; ⌘-click (`PV.tap(..., {mod: "Meta"})`)
  selects one panel, which the single-panel inspector (Quick Edit, Open Viewer) needs.
- A newly drawn arrow or box is not selected: click its midpoint or an edge before
  setting its width. Clear the selection (empty canvas) before drawing, or the drag moves
  the selected objects.
- The kit `type` cue does not reach Quick Edit's marker combobox: open it, scroll the
  option into view with a `call`, click it.
- Take 75's ready waits for `.fb-viewfinder.is-framing` (or `is-pinned`): edit mode opens
  the outline framing, not pinned.
