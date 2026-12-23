# Notebook tour (narrated tutorial): "Getting around the Single-cell analysis notebook"

Video 1 of the notebook series. This folder rebuilds it from nothing with the skill's kit
(`../../kit`). Re-run it after a UI change. When a control moves, fix its selector in
`ui.js` or in the take's storyboard.

```bash
PLEXORA_DEMO_ORION=<Orion tutorial bundle> PLEXORA_PYTHON=<plexora env python> \
  bash build.sh <work dir>                    # draft (DSF 1)
  bash build.sh <work dir> --final            # DSF 3
  bash build.sh <work dir> --scenes-only
  bash build.sh <work dir> --from 50-sidebar  # resume a stopped build at a take
  bash build.sh <work dir> --only 70-save     # re-record on the current server state, then join
```

The output goes in the work dir: `Plexora-Notebook-Tour-1080p.mp4`, a `-720p.mp4` send copy, and a `.vtt` of the narration.

- The scratch server is on port 8791 (`PV_PORT`).
- The demo folder is `/Users/Shared/PlexoraNotebook/CRC` (`PLEXORA_DEMO_DIR`). The notebook writes its results into `CRC/scimap_analysis`, so that path shows on screen.
- The data root is `/Users/Shared/PlexoraNotebookProjects` (`PV_DATA_ROOT`).
- HOME is `<work>/home`.
- Every build empties the data root and HOME.
- `serve.sh` copies the licences into `<work>/lic` and points `BIOCOGNIA_SERVER` at a dead port, so the real licence files are never written. Section 6 of `SKILL.md` covers this.

## Story

The most-used things come first. Each app take after 10 is one press away from the take before it.

| Take | Chapter | What happens | Voice |
|---|---|---|---|
| 00-intro | (scene) | The title over the three crops' nuclei and cells, then the six steps as the voice names them. | a01-a02 |
| 10-open | 1 Open the notebook | Sample_01 in the viewer. Tools → Single-cell analysis is pressed. | b01 |
| 15-choose | 1 | Prepare data: Next, Next, Prepare data (real). Then the chooser: Guided analysis, its numbered steps, then Switch to Custom analysis. | b02-b06 |
| 20-tools | 2 The tools | The left bar's groups. `/` searches ("umap"). A dimmed tool's reason shows as a tooltip. The "Not for this data" fold. Advanced analysis (the library). `[` hides the list and brings it back. | c01-c06 |
| 30-step | 3 Add and run a step | Clustering is added. More options opens. Run clustering (real, ~5 s). Then the plot, the suggested names, the headline and the warning note. | d01-d05 |
| 35-controls | 3 | The state pill, and the step menu (History, Duplicate). The cog: resolution 0.6 → 0.8, then Run as v2 (real). The version chip opens History; v1's call is shown and v1 is made current. Delete with ×, then Z undoes it. | e01-e05 |
| 40-notebook | 3 | Collapse all. A step title opens its step. The notebook is renamed "CRC immune cells". Name groups' menu → View in tissue (pressed). | f01-f04 |
| 45-tissue | 3 | The viewer coloured by cell_type, with the legend. Back to analysis. | g01 |
| 50-sidebar | 4 The plot sidebar | Click a plot to pin it. The cards; `3` and `1` switch them. How to read this. Display → Horizontal. The SCIMAP Pro call is copied. Figure Builder. `]` hides the sidebar and brings it back. | h01-h06 |
| 60-topbar | 5 The top bar | The dataset chip (images). View data. ROIs: import, or draw. Subsets: add one with the immune cell types, named "Immune", then Done. It is used at once, and the data picker and chip show it. Image viewer. | i01-i06 |
| 70-save | 6 Save | The Saved pill. Save data with Jupyter notebook ticked: Save (real). The Notebook menu: its list, New notebook…, Rename, Export…. | j01-j03 |
| 90-end | (scene) | "Pick a tool, run it, read it, and save." Then the logo card. | z01 |

Left out on purpose:
- Settings → Account (licence isolation).
- AI chat.
- The tools one by one. Video 2 onward covers them.

## State between takes

`build.sh` runs the app takes in order on one fresh server, and each starts from what the one before it left. `prep.mjs` does the unfilmed work. Its header lists the steps:

- `dataset` runs before everything.
- `warm` runs before 10.
- `notebook` runs before 15. It makes the notebook the take-10 press would.
- `build` and `second` run before 40. `build` names the groups and adds UMAP, Cell composition and Cell–cell interaction. `second` makes a second notebook, "Neighborhoods", so the Notebook menu lists two.
- `view` runs before 45. It presses View in tissue for real, so 45 films where it lands.

For re-records during development, save and restore the scratch state with APFS clones (`cp -cR` of the data root, the demo folder's `scimap_analysis` and HOME). Then restart the server with `PV_KEEP_DATA=1`. A probe that clicks a step head changes the notebook: collapse state persists. Restore before every recording.

## UI the takes use (`ui.js`)

- **Left bar:** `aside.sm-sidebar .sm-tools`, `UI.search` (`/`), `UI.tool(id)` (`[data-tool=<id>]`), the "Not for this data" `UI.fold`, `UI.library` (Advanced analysis).
- **Steps:** `.sm-cell[data-cell]` found by `.sm-cell-title` (`stepEl`, `inStep`).
- **The step header:**
  - `UI.state` (pill)
  - `UI.version` (chip)
  - `UI.menuBtn` (⋯)
  - `UI.cog`
  - `UI.del` (×)
  - `button.sm-more`
  - `.sm-headline`
  - `.sm-result-note.is-warn`
- **The plot sidebar:**
  - `.sm-insp-head`
  - `.sm-insp-pin`
  - `UI.card(name)`
  - `UI.section("How to read this" | "Display")`
  - `UI.copyCall`
  - `UI.fb` (Figure Builder)
- **The top bar:**
  - `UI.chip` (dataset)
  - `UI.dataPick`
  - `UI.viewData`
  - `UI.rois`
  - `UI.subsets`
  - `UI.save`
  - `UI.nbMenu`
  - `UI.viewer`
  - `.sm-saved`
- **The subset editor:** `button.sb-add-first`, then the condition rows, `input.sb-card-name`, and `button.sb-done`.

## Traps found while filming

- **A native `title` never shows in a capture.** The app's tooltip service shows `data-tooltip` immediately. A dimmed tool row's reason used to be a `title`; it is now `data-tooltip` (fixed in the app).
- **A ghost pointer.** Chrome is headed (`headless:false`), so the desk's real mouse, resting over its window, sent the page trusted moves. Plotly hover labels and tooltips then appeared at one fixed spot. `record.mjs` now moves the window off-screen.
- **A tap's click lands at `t + move + pause`.** A `wait` cue at or before that time holds the timeline before the click, and the take deadlocks.
- **A press on a bar opens the drill menu.** To pin a plot, click its blank title row instead.
- **An open accordion pushes later sections below the fold.** Close "How to read this" before tapping Display.
- **A resting cursor over a plot shows Plotly's hover label.** Park it in the gutter ([1525, 300] or [1525, 790]) before a wait, or while a dialog closes over a plot.
- **A new subset is used for analysis as soon as the editor's Done is pressed.** That adds a step "Subset" and a toast.
- **Title-bar Run all only shows when a step is runnable.** Don't narrate it on a notebook where every step is done.
- **Guided analysis adds an unrun Check quality step.** Switching to Custom keeps that step. Adding Clustering in 30 takes its place, so the step numbers stay 01, 02, and so on.
- **Clicking a step head toggles its collapse, and that persists.** Probes change the next recording, so restore the snapshot first.
- **A frozen fade once left a white veil over the notebook for 6 s** (take 15, after the chooser closed). It did not happen again on a re-run. `record.mjs` now finishes any finite animation still running a second past its own length.
- **Plotly hover labels from the cursor's own path.** The first move of a take starts at the kit's default spot ([1300, 720]), which may be over a plot. Take 35 jumps to the gutter at 0 s. A click whose dialog closes over a tooltipped control leaves the cursor on it, so take 15 clicks the Guided card's icon, not its centre.

The shipped final (DSF 3) was rendered one take at a time, each from an APFS snapshot of the state the take was approved on, and then joined with `join.py`.

