# Viewer tour: rebuild folder

A narrated explainer (about 2:40) of getting around the main image viewer, in the order people use the tools. It is filmed in the real app, frame by frame, with the kit in `../../kit`.

This folder rebuilds the video from scratch, so a small UI change costs one command, not a re-plan:

```bash
export PLEXORA_DEMO_ORION=<Orion tutorial bundle: holds publish/ and staging/>
export PLEXORA_PYTHON=<the plexora environment's python>
export PLEXORA_SRC=<plexora checkout to film>   # optional; default this repo. Use a clean worktree of main
bash build.sh <work dir>            # draft, DSF 1
bash build.sh <work dir> --final    # final, DSF 3
bash build.sh <work dir> --only 30-contrast --no-data   # one take again, then the join
```

Output: `<work>/Plexora-Viewer-Tour-1080p.mp4`, `-720p.mp4` and `.vtt`.

The build does the following:
- copies the kit into the work dir
- builds the data copies
- voices `vo_script.json` with Kokoro (`af_heart`, 0.95)
- starts a scratch Plexora on :8791 with an empty data root, the real licence dir and a scratch HOME
- makes the three projects through the app's own screens (`prep.mjs`)
- films every take, checks every frame (0 unsettled), and joins the takes with crossfades and the narration (`join.py`)

## Story

One question carries the tour: *where are the immune cells in this tumour?* The image is Orion CRC crop C34: tumour glands (Pan-CK, green) beside a band of immune cells (CD45, red). There are three parts and nine steps. The HUD (top right) reads "Viewer tour · <step> · k of 9".

| Take | Page | Step | What happens (real clicks unless noted) | Narration |
|---|---|---|---|---|
| 00-intro | scenes.html | — | The title, the three parts with their nine steps, then the question over Sample_01's real cells | v00, v01 |
| 10-select | sample_01 | 1 | Part 1 card. A row click selects CD45 and switches it on; the swatch turns it red; the eye hides and shows Hoechst; K, K steps the selected row through the markers; Esc puts it back | v03–v06 |
| 20-add-search | sample_01 | 2, 3 | Add slot adds Argo550; its name box, typed "pan", gives Pan-CK; the swatch turns it green | v07–v09 |
| 30-contrast | sample_01 | 4 | CD45 selected; the contrast bar's minimum dragged up and its maximum dragged down (real drags); the Auto wand | v10–v12 |
| 40-cells | sample_01 | 5 | Part 2 card. Close on the tumour edge: Outlines, Filled, None, Outlines; T twice | v14–v16 |
| 50-names | new_image | 6 | Rows read Channel 1…; Upload channel names → Browse → channel_names.csv → Open; the names fill in | v17–v19 |
| 60-saved-views | sample_01 | 7 | Part 3 card. M saves the close view; zoom out; the pin's tray; the thumbnail flies back | v21, v22 |
| 70-overview | sample_01 | 8 | The overview map's lens; its box dragged; a click on the map | v23 |
| 80-menu | sample_01 | 9 | Image card "•••": Copy rendering settings | v24, v26 |
| 85-paste | sample_02 | 9 | "•••": Paste rendering settings (Sample_02 takes Sample_01's look); Clear rendering settings; Undo | v27, v28 |
| 88-log | sample_01 | 9 | Pan-CK on a wide window [600, 9000], so it is dim; "•••": Log brightness lifts it. Log's effect depends on the window: with Pan-CK on [200, 3800] it floods, and on C37 with the pasted look it dims | v25 |
| 90-end | scenes.html | — | The logo and "Explore and analyse spatial biology." | v29 |

There is no "landmark" tool in Plexora. The place-marking tool is **Saved views**: the pin in the sidebar header, or M. It needs the Figure Builder plugin, which the scratch server loads.

## Data (`build_demo_data.sh`, `unname_channels.py`)

| Folder (in `/Users/Shared/PlexoraDemo`) | From | Notes |
|---|---|---|
| `Sample_01/` | crop C34: image, cell mask, cell table | the image the tour follows |
| `Sample_02/` | crop C37 | the image the rendering is pasted onto |
| `New_image/` | C34 again, with the channel names taken out of its OME-XML | `channel_names.csv` beside it holds the names, one per line |

The filmed folder is kept free of user names. The explorer's hostname and home folder are replaced by `stubs.mjs`.

## State between takes

Each take is one document. Every app take therefore sets its own starting rows in `setup` (`UI.channels` → `applyLaunchChannels`, which saves nothing), so a take renders the same alone or in sequence.

Three things persist in the project, so `build.sh` always starts the app phase from a fresh server and fresh projects:
- uploaded channel names
- saved views
- a pasted rendering

The render clipboard lives in sessionStorage, which is per browser, and each take is a new browser. 85-paste therefore puts in it exactly what 80-menu copies, through the menu's own `renderClipboard.copyRendering` call.

## Windows

Windows are in raw 16-bit units, taken from C34's percentiles:

| Channel | Window | Note |
|---|---|---|
| Hoechst | [2000, 14000] | |
| CD45 | [400, 9700] before the contrast step | hazy on purpose |
| CD45 | [2000, 5200] after the contrast step | |
| Pan-CK | [200, 3800] | |

New_image opens with Channel 1 on a collapsed window, which draws black, so 50-names gives it Hoechst's window. In 40-cells the cells are drawn at the viewer's own Opacity 50%: Filled at 100% is a white sheet at that zoom.

The contrast drags in 30-contrast are not native. Chrome drops a native range-input drag when the recorder takes its screenshot, so `slide()` (ui.js) moves the handle with the cursor through the slider's own `input` / `change` events. The image camera's `"free"` key (pv.js) hands the view back to the app when the take films the app's own navigation: the saved view flying back, the overview map.

## UI the takes depend on

`ui.js` holds the shared targets; each storyboard names the rest in its header. If a take misses a control after a UI change, look here first:

| Area | Selectors |
|---|---|
| Image card | `[data-layer-card="__image__"]`, `.layer-card-menu` (•••) |
| Channel rows | `.channel-slot[data-slot]` with `.marker-combobox-input` (name and search), `.channel-color-swatch`, `.channel-slot-eye`, `.channel-slot-auto` |
| Add and search | `#add_channel_button`; `.marker-combobox-option[data-value]`; `.color-swatch-popover.is-open .color-swatch-option[title]` |
| Contrast bar | `#channel_contrast`: `.plx-slider-track`, `--plx-lo`/`--plx-hi`, `#channel_contrast_min` (its min/max give the log scale), `.channel-contrast-next` (K) |
| Cells | `#cell_display_control`, `#cell_mode_outlines` / `_filled` / `_none`; key T |
| Channel names | `#channels_upload_icon`, the dialog's "Browse…", `.plx-explorer-name`, `.plx-explorer-primary` |
| Saved views | `#viewer_bookmark_button`, key M, `.plx-bookmark-open` |
| Overview map | `button.viewer-mini-map-lens`, `#viewer_mini_map`, `.viewer-mini-map-indicator` |
| Image menu | items by aria-label: "Log brightness", "Copy rendering settings", "Paste rendering settings", "Clear rendering settings…"; the notice's "Undo" |

The kit gained `down` / `up` cues for this video (a real drag: press, carry, release). `ui.js`'s `drag()` uses them.
