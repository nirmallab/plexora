# Segment & Quantify (narrated tutorial)

This folder rebuilds the narrated Segment & Quantify video from nothing, using the skill's
kit (`../../kit`). Re-run it after a UI change. When a control moves, fix its selector in
`ui.js` or in the take's storyboard, then render again.

```bash
PLEXORA_DEMO_ORION=<Orion tutorial bundle> PLEXORA_PYTHON=<plexora env python> \
  bash build.sh <work dir>              # draft (DSF 1)
  bash build.sh <work dir> --final      # DSF 3
  bash build.sh <work dir> --scenes-only
  bash build.sh <work dir> --final --from 50-review   # resume a stopped build at a take
```

The build writes three files to the work dir:
- `Plexora-Segment-and-Quantify-1080p.mp4`;
- a `-720p.mp4` send copy;
- a `.vtt` of the narration.

Paths and ports:
- The scratch server runs on port 8796 (`PV_PORT`).
- The demo folder is `/Users/Shared/PlexoraSegmentation/images` (`PLEXORA_DEMO_DIR`). The run writes its masks and table there, beside the image.
- The data root is `/Users/Shared/PlexoraSegmentation/projects` (`PV_DATA_ROOT`). It is emptied on every build, and the scratch segmentation runtime (`.runtimes`) is installed into it.
- HOME is `<work>/home-seg`, which holds the InstanSeg weights and pip's cache.

Afterwards, stop the server with `kill $(cat <work>/server.pid)` and remove `/Users/Shared/PlexoraSegmentation`.

## Story

One sample, from pixels to cells, in the order a user meets things.

| Take | Chapter | What happens | Voice |
|---|---|---|---|
| 00-intro | (scene) | Title. A scan line draws the run's own outlines on the tissue while the count climbs to the real cell count. Six real rows of the table. The four steps. | a01-a03 |
| 10-open | Open | A sample with no mask. Tools → Segment & Quantify. The sidebar card and the page beside the image. | b01-b03 |
| 15-setup | First time | "Set up segmentation": what it installs and where, and "About 1 GB". Set up is pressed, then install → check → download InstanSeg runs for real (a cut). Caption: the app's own setup seconds. | s01-s04 |
| 20-model | Model | "Quantify from a mask". The model menu, which lists InstanSeg only. "Add models…" opens Manage models: Cellpose-SAM, its licence line, the tick and Install are ringed, never clicked. Inputs, adding SMA, Find Nuclei/Cells/Both, Grow, Settings (seed and mask thresholds), the pixel size from the file. | b04, c01-c09 |
| 30-preview | Preview | Fly to the tumour edge. Preview this view (real, a cut), then Nuclei / Cells / Both. Auto-optimize runs for real (a cut), its suggestion is taken, and Fine-tune is pointed at. | d01-d07 |
| 40-run | Run | The measurements (Shape and Cell compartments switched on), the files, the device, Run. The real run is a cut; the caption gives the run's own seconds. | e01-e05 |
| 50-review | Review | The count. The page folded: outlines on the whole section, then a close-up. The hover card of the cell nearest the close-up's centre. The correction bar. The files. Next / Revert. | f01-f07 |
| 60-use | Use | Tools → Thresholding: the table feeds the other tools. | g01 |
| 190-end | (scene) | "Choose, preview, run, review. / From pixels to cells." → logo card. | z01 |

The setup, the preview, Auto-optimize and the run are real, on this Mac. Every number on
screen comes from them.

## Data

- `Sample_01` is the Orion CRC crop C34: 2065 x 2065 px, 0.325 µm/px, 19 channels.
  `build_demo_data.sh` copies only the image, so there is no mask and no table.
- The look, in raw units:
  - Hoechst `#3a5596` [2000, 14000];
  - Pan-CK `#2ee86b` [600, 7000];
  - CD45 `#ff2b2b` [1600, 9000], switched off in Review so the outlines read.
- Camera poses (image px, `ui.js`): `WHOLE`, `EDGE` (the preview area, 769 x 700 px) and `CLOSE` (1640, 1080).
- `scenes/make_assets.py` runs after the app takes. From the run's mask and table it writes:
  - the intro's field and outlines;
  - the count;
  - six rows, with Area shown in µm² through the table's pixel size.

## State between takes

- Each take is a fresh browser. The tool keeps its step, its choices and the run in localStorage, so every `video.json` names `"storage": "@DIR@/storage.json"`: kit `record.mjs` loads that file and saves to it, and `build.sh` deletes it on a fresh build.
- `prep.mjs` does what no take films:
  - `open` opens the image the way a user does;
  - `warm` loads the tiles;
  - `job` waits after take 40 until the run is done and added to the project.
- Take 50 opens the reloaded page.

## UI the takes use

`ui.js` names every target:
- **Model page:** `.sq-model-field` and `.plx-dd-item`, the "Add models…" item, Manage models (`.sq-mm`, `.sq-check`, the Install button and Close), `button.sq-add.plx-dd`, `#sq_grow`, the Settings rows and the footer's pixel size.
- **Preview page:** `.sq-hero`, Auto-optimize, the Compare grid (`.sq-grid`, `.sq-grid-actions`) and Fine-tune.
- **Run page:** the save card, the files and the device line.
- **Review page:**
  - `.sq-hero`, `.sq-file`, `.sq-next`, Revert;
  - the correction bar `#sq_edit_bar`;
  - the hover card, via `UI.sq().edit.hoverAt([x, y])`;
  - the outline opacity `#cell_layer_opacity`.
- `UI.primary` is the page footer's primary button.

## Traps

- **The plexora env has torch, so the setup page would never show.** `first-run/usercustomize.py` hides torch from the server process only (`PV_HIDE_TORCH=1`, popped at once). pip and the worker still see it, as in the desktop app, whose Python has none. Nothing of the user's own setup is used or touched: no runtime, weights or model registry is linked in.
- **The worker puts the scratch runtime first, but the env's packages are still on its path.**
  - A fresh setup on 2026-12-21 took torch 2.16, which has no `torch.jit.load`, and every preview failed with 422.
  - Setup now asks for `torch<2.16` (segquant `server/setup.py TORCH_CAP`).
- **The setup and the waits render slower than real time.** Progress states arrive early in video time, so never caption a held wait as the real duration. Captions read the app's own clocks instead:
  - `status.setup.seconds`;
  - the preview's `seconds`;
  - the job's `steps`.
- **Adding the run to the project reloads the page** (core `notify_viewers` over the agent bridge), and a reload ends a take. `stubs.mjs` aborts `/agent/v1/*/commands` in take 40 only.
- **Auto-optimize opens the Compare grid by itself.** Do not click Compare: its backdrop blocks the click.
- **Paths on screen.** `stubs.mjs` rewrites HOME and the scratch path in segquant's API answers to `/Users/alex`, and stubs `/fs_places` and `/list_dir` for the demo folder.
- **The HUD starts at take 20.** Take 10 has none, so it never shows "0 of 4".

App fixes found while filming (2026-12-21), each with a test:
- Preview patches were drawn over Review's cells.
- The pixel size from the file read "as set here".
- Corrections said "not in the project" after the run was added.
- The hover card labelled px² as µm².
- Setup installed torch 2.16.
