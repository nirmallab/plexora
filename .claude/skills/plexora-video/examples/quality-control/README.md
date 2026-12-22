# Quality Control (narrated tutorial)

This folder has everything needed to rebuild the narrated Quality Control video from
nothing, using the skill's kit (`../../kit`). Re-run it after a UI change. When a control
moves, fix its selector in `ui.js` or in the take's storyboard and render again.

```bash
PLEXORA_DEMO_ORION=<Orion tutorial bundle> PLEXORA_PYTHON=<plexora env python> \
  bash build.sh <work dir>              # draft (DSF 1)
  bash build.sh <work dir> --final      # DSF 3
  bash build.sh <work dir> --no-data    # keep the demo folder as it is
  bash build.sh <work dir> --scenes-only
  bash build.sh <work dir> --final --from 50-review        # resume a stopped build at a take
```

Output in the work dir: `Plexora-Quality-Control-1080p.mp4`, a `-720p.mp4` send copy and
a `.vtt` of the narration.

The scratch server runs on port 8797 (`PV_PORT`). The demo folder the app reads is
`/Users/Shared/PlexoraQC/Images` (`PLEXORA_DEMO_DIR`). The data root the app writes is
`/Users/Shared/PlexoraQC/Projects` (`PV_DATA_ROOT`) and is emptied on every build.
Remove `/Users/Shared/PlexoraQC` when done.

## Story

One sample, one question: "can I trust this image?" The checks run first, then the user
reviews what they found, marks what they missed, and sees what is left out.

| Take | Chapter | What happens | Voice |
|---|---|---|---|
| 00-intro | (scene) | title; the tissue; the five categories with colours; an arc and a debris box drawn on it; the five steps | a01-a03 |
| 10-open | Open | Tools -> Quality Control; the first-open setup dialog -> Continue; the panel: Registration (1 DNA: needs two rounds), Low quality staining (read in an AI session) | b01-b06 |
| 20-blur | Run the checks | Blur Run (a real wait, cut; the caption gives the real time); 0.0%; Heatmap on and off | c01-c03 |
| 30-artifacts | Run the checks | Artifacts Run (real, ~17 s, cut); one debris; per-category thresholds; hover card on the debris; click shows PD-1; ⋯ -> Add artifact regions to ROI QC -> Add regions | d01-d04 |
| 40-segmentation | Run the checks | Segmentation Run (real, cut); Under/Over; Cell size tab: Large/Small/Irregular; close-up with outlines | e01-e02 |
| 50-review | Review the findings | ROI tree: regions, then cells by reason; the filled-dot (debris, left out) and ring (too small, kept) rows; a click on "In debris or foreign object" frames its cells (the image camera goes `free`); the region's ⋯ menu (approve/hide/trace/delete); strictness pointed at | f01-f05 |
| 60-draw | Mark what they miss | Add ROIs -> "Tissue / acquisition artifact" -> freehand round the bright arc (a hedged user judgement: no check flags it) -> Done | g01-g04 |
| 70-after | Leave out and export | hover a cell inside: Excluded; the category's ⋯ "Counts toward exclusions" (ringed, not clicked); the download menu; "Save into CSV file…" ringed | h01-h02, i01-i02 |
| 90-ai | (Leave out and export) | the AI button; Plexora AI dialog; AI Quality Control block ringed; cursor on "QC with Plexora AI", no click; Escape | j01 |
| 190-end | (scene) | "Run the checks. Look at what they find." / "Mark what they miss. Then analyse." -> logo card | z01 |

Left out: Registration's run (Orion has one DNA round, so it can only compare against a
picked channel), and an AI run (it spends credits).

## Data

- `Sample_01` is the Orion CRC crop C39 (`PV_SAMPLE`; 2058 x 2058 px, 0.325 µm/px), the
  bundle's QC example (high background). `build_demo_data.sh` copies image, cellMask and
  the cell table (12,018 cells).
- Real findings on it: Blur 0.0%; Artifacts 1 debris (PD-1, 9 cells, score 0.93);
  Segmentation under <0.1%, over 0.0%, large 4, small 9, irregular 3; a bright C-shaped
  Hoechst arc that no check flags (the region drawn round it holds ~860 cells).
- Look: Hoechst `#3a6fd8` [3800, 16000], PD-1 `#ff2b2b` [300, 2600] (raw units).
- Places (`ui.js PLACES`, image px [x, y, width]): whole, debris [1839, 358, 520], arc,
  arcClose; `ARC` is the freehand path.

## State between takes

The app takes run in order on one fresh server. 10 answers the first-open dialog; 20, 30
and 40 run the checks for real; 30 writes the debris region; 60 draws the arc region; 50
and 70 read them. `prep.mjs` only opens the project, attaches mask + table, and warms the
tiles: it does not open QC, because take 10 films the first open.

## Stubs (`stubs.mjs`)

- Folder listings are filtered (privacy).
- `/ai/v1/balance` is fetched and rewritten to 2,480 credits, with member, product and
  org fields removed. `POST /ai/v1/runs` is refused, so nothing can spend credits.

## UI the takes use

`ui.js` names every target: the QC sections (`#qc_tool_<k>`, fold `#qc_<k>_fold`, run
`#qc_<k>_run`; sections are an accordion, so a control in a folded section cannot be
clicked), `#qc_art_cats .qc-art-cat[data-key]`, `#qc_art_edit`, `#qc_seg_tab_errors|size`,
`#qc_add_roi` and its picker, `#qc_draw_tool_<tool>`, `button[data-state=done]`,
`#qc_tree .qc-row[data-key]` with `.qc-row-more`, `#qc_strictness`, `#qc_download`, menus
`.qc-menu .qc-menu-item`, the AI launcher `.plx-ai-launcher` (a `section`, not a `dialog`).

## Traps

- `#qc_art_summary` holds a bare count ("1"); the brackets are CSS. Wait on `/^\d+$/`.
- A real wait's cue reads `PV.state.lastHeld` for the caption, so the caption gives the
  time that run really took.
- QC hides every region category on each page load (`_hidOnLoad`; its eye brings it back):
  takes 50 and 70 call `UI.showRegions()` from cues after the load.
- The kit fits the image camera every frame: a click that makes the app move the view
  (a reason row framing its cells) needs a `"free"` key, or the move is undone.
- QC turns cell outlines back on whenever its panel reloads: set the cell mode from a
  track every frame (`UI.cellMode`).
- The hover card drops between frames (OSD reports a leave for a still pointer): hold it
  with `holdHover` from a track.
- A drag's start point is read when its move cue starts: never while the screen camera
  is moving, and never under the draw bar (the 60-draw `draw` pose leaves room).
- The Artifact Detector caches by fingerprint: with a kept data root (`--from`) it
  answers in a second.
- `build.sh` deletes a take's mp4 before recording it, so a failed take cannot pass on an
  older run's video.
