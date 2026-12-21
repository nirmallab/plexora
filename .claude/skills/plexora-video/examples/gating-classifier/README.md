# Thresholding and the Single Cell Classifier (two-part tutorial)

Everything needed to rebuild the narrated video from nothing, with the skill's kit
(`../../kit`). Re-run it after a UI change; when a control moves, fix the selector
in `ui.js` or the take's storyboard and re-render that take (`--only`).

```bash
PLEXORA_DEMO_ORION=<Orion tutorial bundle> PLEXORA_PYTHON=<plexora env python> \
  bash build.sh <work dir>            # draft (DSF 1)
  bash build.sh <work dir> --final    # DSF 3
  bash build.sh <work dir> --only 40-weak 50-uneven --no-data
```

Output in the work dir: `Plexora-Gating-and-Classifier-1080p.mp4` (the whole
video), `Plexora-Gating-Part1-*` and `Plexora-Gating-Part2-*` (each part on its
own), each with a `-720p.mp4` send copy and a `.vtt` of the narration.

The scratch server runs on port 8792 (`PV_PORT`), so it can film while another
video uses the kit's usual 8791. The data root is fresh on every build; the demo
folder the app reads is `/Users/Shared/PlexoraGating` (`PLEXORA_DEMO_DIR`).

## Story

Part 1, Thresholding and gating (9 chapters in the corner label):

| Take | Chapter | What happens | Voice |
|---|---|---|---|
| 00-part1 | (scene) | what a gate is: Sample_01's own gland-edge cells and Pan-CK histogram; too low / too high; four markers x two samples with their reviewed gates -> cell types | a01-a06 |
| 10-setup | 1 Set up | Tools -> Thresholding; the first-open dialog (cell ID, X/Y, markers vs metadata); Apply log normalisation; Continue | b01-b04 |
| 20-strong | 2 A strong marker | Pan-CK from the Marker search; histogram; Auto threshold (5.61); gland edge; T; raised by hand to 6.05 | c01-c07 |
| 30-contrast | 3 Contrast is not the gate | the contrast slider over the image = the Image card's bar; brighter / darker, outlines stay | d01-d03 |
| 40-weak | 4 A weak marker | CD4: Auto (about 5.36) calls nearly all; CD3e added as context (Add channel, search, green); gate by hand to 5.80; typed, nudged; context off | e01-e06 |
| 50-uneven | 5 Uneven staining | PD-L1: bright cluster vs faint tumour edge; gate 6.10 -> 6.40, checked in both | f01-f03 |
| 60-background | 6 Background | CD163: Auto (about 5.10) inside the stromal haze; raised to 5.78 | g01-g03 |
| 70-markers | 7 Which markers | X / Z; the Marker list (dots on gated markers); Hoechst, AF1, Argo550 left ungated | h01-h02 |
| 80-no-positives | 8 No positive cells | Sample_02 (C35, no B cells): CD20 ungated = all; Auto 5.50 still splits; gate to the top; caption on failed stains | i01-i04 |
| 90-keep | 9 Keep your gates | autosave; ... -> Save gate version; Download / Load Gates; eraser and Clear all gates pointed at | j01-j04 |

Part 2, the Single Cell Classifier (4 chapters):

| Take | Chapter | What happens | Voice |
|---|---|---|---|
| 100-part2 | (scene) | one number per cell; dim / background / spill-over; examples -> intensity, pixels, neighbours -> every cell | k01-k04 |
| 110-wand | 1 Train on examples | CD68 at a threshold (6.06) outlines the macrophages' neighbours; cog -> Single Cell Classifier; wand (a real run, cut with a wait); white / amber; hover card | l01-l05 |
| 120-label | 2 Correct the calls | Negative + clicks on `CLF.NEG`; one click again removes, once more puts back; Esc; Positive pointed at | m01-m03 |
| 130-review | 3 Review uncertain cells | the app flies to each amber cell (imageCam "free"); keys `CLF.REVIEW`; Esc | n01-n02 |
| 140-retrain | 4 Train again and keep | play; fewer positives; the filled dot in the Marker list; Download Cells; eraser pointed at | o01-o05 |
| 190-end | (scene) | "Gate what has a clean threshold. Teach the classifier what does not." -> logo card | z01 |

## Data

- `Sample_01` = Orion CRC crop C34 (tumour glands beside an immune band), `Sample_02` =
  C35 (no B cells). Image, mask and cell table from the bundle (`build_demo_data.sh`).
  The tables hold raw mean intensities, so the first open asks for log normalisation.
- Gate values (`ui.js` `GATES`) sit near the bundle's reviewed gates (`staging/gates.csv`:
  C34 Pan-CK 6.11, CD4 5.805, PD-L1 6.4, CD163 5.78, CD68 6.33). Auto threshold values
  quoted above are what the app's GMM gives on these tables.
- Fields (image px) were found from the table (`regions`-style scans: borderline cells
  of each scenario): Pan-CK edge (1300, 765), CD4 (650, 1215), PD-L1 bright (1500, 990)
  and faint (330, 915), CD163 haze (350, 1490), CD68 (1550, 1090), CD20 calls on C35
  (620, 980).
- `clf_cells.js`: the CD68 cells labelled negative and the review keys, chosen by
  looking at the wand's first run (deterministic: 1,550 / 6,257 positive, 235
  uncertain on C34). If the classifier changes, look again: render the field with the
  borderline positives numbered, pick cells whose CD68 sits on a neighbouring
  macrophage, and step the review (`prep.mjs clf wand label`, then press S through it).

## State between takes

Takes run in order on one server; each take's `setup` also sets what it needs (the
gated marker and its gate, channels, outlines at 100 %, the Image card folded), so a
take re-rendered alone looks the same. What a setup cannot do is done by `prep.mjs`
before it: `confirm` (the first-open dialog, when 10-setup is not filmed) and
`clf wand|label|review` (the Part 2 state). Classifier mode and runs persist in the
project, so Part 2 takes always follow each other.

## UI the takes use

| Thing | Selector |
|---|---|
| Tools menu / Thresholding | `#navbarToolsDropdown`, `a.dropdown-item[data-tool="gating"]` |
| First-open dialog | `dialog.requirements-modal`, `.requirement-field` (label text), `.requirement-inline-check input`, `.requirement-help`, `[data-action="save"]` |
| Marker box / options | `#gate_marker_select input`, `.marker-combobox-option[data-value]` |
| Auto threshold / eraser / ... | `#gate_auto_button`, `#gate_clear_button`, `#gating_more_button` |
| Gate slider | `#gate_slider` (PlexoraSlider, linear in log1p units), `#gate_min_value`, `#gate_nudge_up` |
| Histogram | `#gate_distribution_plot` |
| Contrast over the image | `#gate_contrast_control` (log-scaled raw window; same as Image Channels) |
| Files | `#gating_upload_icon` Load Gates, `#gating_download_icon` Download Gates |
| Footer | `#gate_panel_footer` (Z / X) |
| Mode | `#gating_mode_button` -> "Single Cell Classifier" |
| Classifier | `#clf_run_button` (wand), `#clf_positive_button`, `#clf_negative_button`, `#clf_train_button`, `#clf_summary`, `#clf_status`, `#clf_review_button`, `#clf_review_bar`, `#clf_download_button`, `#clf_revert_button` |

Range drags go through `slide()` (Chrome drops a native range drag while the recorder
screenshots): the input gets the value under the cursor each frame, "change" on release.

## Traps (each cost a draft)

- **The Image card and the Thresholding card fold each other.** Thresholding is a tool card (`section.tool-card[data-tool-card="gating"]`, title button `.tool-card-title`), not a layer card. Opening Image
  (`.layer-card-header`) hides the gate slider; a slide or a typed value after it
  does nothing. Take 40 taps the Thresholding header (`UI.gateHeader`) before
  touching the gate again; `UI.imageCardOpen(false)` in a setup also unfolds Thresholding.
- **Gating opens its outline layer at 70 %.** `UI.outlines` sets the active layer's
  opacity to 1 and tells the tool, so it keeps it.
- **The marker list narrows to the text in the box** a moment after it opens.
  Take 70 presses Backspace first, then types to pick the marker it closes on.
- **The add-slot row** (`#add_channel_button`, `.channel-slot-add`) has no `data-slot`;
  `UI.rows()` skips it. Find a new channel's row by name (`UI.row("CD3e")`).
- **A context channel on co-expressing cells sums to white**: CD3e is dimmed
  (`UI.window`) as it arrives over CD4.
