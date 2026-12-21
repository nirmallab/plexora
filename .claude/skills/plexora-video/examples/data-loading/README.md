# Plexora · Data loading

A narrated explainer of about 108 s at 1080p30: how to load your data into
Plexora. A hook (one image, its mask, its cell table), then five steps, each
opened by a step card: 1 prepare your data (a folder per sample; folders make
a dataset), 2 open an image, 3 add its mask and cell data, 4 build a dataset,
5 switch between images (from the thumbnail list, then with the arrow), down
to single cells. The end card is the logo and "Explore and analyse spatial
biology."

Made on 2026-12-20 from the user's brief, revised three times from their notes.
Round 3 was planned with the explainer-video and motion-art-direction skills of
github.com/iart-ai/motion-skills, at the user's request: one message, one sample
followed through, script first (the narration sets the timing), one motion
language, one "wow" moment (the mask's outlines landing on the image's cells),
key words in the picture instead of sentence captions. The kit is the house kit
(`../../kit`). This folder holds everything needed to rebuild the video.

## Rebuild

```bash
export PLEXORA_DEMO_EXEMPLAR=<MCMICRO exemplar-001 folder>      # registration/, segmentation/, quantification/, markers.csv
export PLEXORA_DEMO_ORION=<Orion CRC tutorial bundle folder>    # publish/ (crops + masks), staging/cells/*.csv
export PLEXORA_PYTHON=<plexora env>/bin/python
export PLEXORA_SRC=<plexora checkout to film>                   # optional; default this repo. Use a clean worktree of main
bash build.sh <work dir>            # draft: DSF 1, ~6 min, previews in takes/*/out/preview
bash build.sh <work dir> --final    # DSF 3, ~35 min
bash build.sh <work dir> --only 80-explore --no-data   # one take again, then re-join
```

The output is `<work>/Plexora-Data-Loading-1080p.mp4` with its narration, a 720p copy
for sending (about 24 MB) and `Plexora-Data-Loading-1080p.vtt` (the narration as subtitles).
Use a work dir outside the repo, such as the session scratchpad. It holds the kit copy,
`node_modules`, an ffmpeg with libx264, the data copies, the scratch data root and
the renders.

The build:
1. `build_demo_data.sh` copies the data into `<work>/src` under the names
   the video shows (`Sample_01.ome.tif`, `Sample_01_mask.ome.tif`, `Sample_01.csv`).
   `name_channels.py` writes the marker names from `markers.csv` into the copied
   exemplar image's OME-XML. The image is opened on its own, not as a folder, so
   without names it would show "Channel 1…12".
2. `scenes/make_assets.py` makes the animated scenes' pictures from that data: the channel layers, the mask, the outlines, real table rows and a sample of the real cell positions (the drifting background).
3. It records each take. `reset_demo.sh` restores `/Users/Shared/PlexoraDemo` (the
   folder the explorer shows on screen). `serve.sh` starts a scratch Plexora on :8791
   with an empty data root and HOME, the real licence dir, no token and no library.
   One data root serves every app take: the state builds up as a user's would.
4. `prep.mjs` does the real work between takes (see below) and opens each viewer
   once before it is filmed.
5. `join.py` crossfades the takes together, moves every take's narration lines and
   clicks onto the joined timeline, mixes them (`../../kit/mix.py`) and muxes them in.

## Narration

`vo_script.json` holds the lines; Kokoro `af_heart` at 0.95 voices them locally
(`../../kit/tts.py`, set up once per work dir by `audio_setup.sh`). Lines that go
with clicks are split ("Click Browse," / "find the image," / "and open it.") so
each lands on its click. Each storyboard places its lines with `voice: [[t, id]]`
on its own clock. To change a line: edit `vo_script.json`, re-run `build.sh`
(it re-voices when the script is newer), then check the line still fits before
the next one (`<work>/vo/vo/durations.json`).

## The takes

Every page load needs its own take, because the recorder holds one document.

| Take | Length | What happens (all real UI unless noted) | Narration |
|---|---|---|---|
| `00-intro` | 25.0 s | `scenes/scenes.html?part=intro`. The title; the real exemplar field builds channel by channel; its mask sweeps in and its CSV rows stream in (the real cell count). Step 1 card. A `Sample_01/` folder holds the three; the voice names each and it lights gold; the mask's outlines lift off and land on the image's cells; CSV / H5AD / SpatialData chips. The cards fold into the folder, three folders make `Dataset/`, the camera pushes into Sample_01. | v01–v05 |
| `10-open-image` | 9.0 s | Step 2 card. Home card → *Browse* → explorer → double-click Sample_01 → `Sample_01.ome.tif` → press *Open*. | v06, v07a–c |
| `20-image-only` | 7.6 s | The image alone in the viewer (DNA). Step 3 card. Press *Add Seg Mask / Data*. | v08, v09 |
| `30-add-data` | 13.0 s | The edit page. Mask *Browse…* → `Sample_01_mask.ome.tif` → *Select*; Data *Browse…* → `Sample_01.csv` → *Select*. The page scrolls, then press *Save*. | v10a–c |
| `40-viewer-data` | 10.6 s | ECAD, CD45 and SMA come up, then *Centroids*, then *Outlines*; the camera moves to the Scene 1 field. *File* → press *Samples…*. | v11a, v11b, v12 |
| `50-samples-dataset` | 19.2 s | Step 4 card. The Samples page with sample_01. *New Dataset…* → *Browse* → crumb PlexoraDemo → Dataset → *Choose folder* → the table (all Matched) → *Create 3 samples* (real; `wait`) → press *Open dataset*. | v13–v16 |
| `60-dataset-page` | 2.8 s | The dataset's Samples page with three cards. Press Sample_01. | – |
| `70-switch-image` | 6.2 s | Step 5 card over Sample_01. The camera moves in on the dataset navigation; "1 / 3" opens the thumbnails; press Sample_03. | v17, v18 |
| `75-switch-arrow` | 3.0 s | Sample_03, "3 / 3" ringed, same channels; press the previous-sample arrow. | v19a |
| `80-explore` | 9.6 s | Sample_02, "2 / 3" ringed; the camera pulls out; SMA eases in, a flight to single cells, Pan-CK out and CD68 in. | v19b, v20 |
| `90-end` | 6.4 s | `scenes.html?part=end`: the mark and wordmark, a gold rule, "Explore and analyse spatial biology."; a low chord under it. | v21 |

Crossfades between takes are listed in `join.py` (`FADES`). Frame 0 of each take is
the kit's fade-in (black) and is dropped.

**A click that opens another page is pressed, not sent.** This covers *Open*,
*Add Seg Mask / Data*, *Save*, *Samples…*, *Open dataset*, a card and a dataset
image. The recorder reads the page after every frame, and that read fails once
the page starts to navigate. So those taps use `PV.tap(..., {press: true})`: the
focus ring, the cursor's press and the ripple, with no click sent. The work the
click would do is then done for real by `prep.mjs`, and the next take films the
page it opens:

| After take | `prep.mjs` | Does |
|---|---|---|
| 10 | `open-image` | The same clicks, sent: creates project `sample_01`, image only. |
| 30 | `add-data` | Types the same two paths and clicks Save. It waits for the viewer. |
| 50 | (none) | Take 50 itself creates the dataset; `build.sh` reads its id from `datasets.json`. |

Every other click is a real mouse click.

**Every click is marked.** The kit draws a gold ring that closes in on the control
as the cursor arrives, then a ripple leaving it on the press (`pv.js`). The kit's
cursor and rings are manual popovers, re-raised every frame, so they stay above
Plexora's modal dialogs and the explorer (the browser's top layer).

## Real, stubbed, chosen

- **Real.** The files, the explorer, the edit page, the Samples page, the importer's
  matching and the dataset table, the imports, the viewer, the masks, the centroids,
  the dataset drop-down and channel rendering. Nothing on screen in the app is drawn
  by the video.
- **Stubbed (`stubs.mjs`), for privacy only.**
  - `/fs_places` has its hostname blanked (the explorer title said "on <machine>") and Home set to the demo folder.
  - `/list_dir` is redirected to the demo folder for the explorer's first listing (the home folder), so the explorer opens there.
- **Chosen for looks.**
  - Channel windows, set in `setup` and by storyboard cues. They are raw 16-bit units from the images' own percentiles (lo ≈ p90, hi ≈ p99.7), not tuned by eye.
  - Point size 0.4 for centroids (take 40 setup). At the default size the centroids bury the tissue at whole-image zoom.
  - Data:
    - Single image: MCMICRO exemplar-001, with its channel names written into the copy.
    - Dataset: Orion CRC crops C06, C27 and C37, picked by eye for clear glands and stroma.

## When the UI changes

Re-run a draft (`bash build.sh <work>`) and read the contact sheets
(`takes/*/out/preview`). Each storyboard's header lists the selectors it depends on.
If a selector moves, the cursor goes to the wrong place or a `wait` times out. The usual edits:

| UI piece | Where it is used | What to update |
|---|---|---|
| Home card `#quick_view_go` | 10, `prep.mjs` | the `tap` selector |
| Explorer (`.plx-explorer-name`, `.plx-explorer-crumb`, `.plx-explorer-primary`) | 10, 30, 50, `prep.mjs` | `name()` / `crumb()` helpers |
| `/fs_places` and `/list_dir` payloads | all | `stubs.mjs` |
| *Add Seg Mask / Data* (`#cell_data_cta`) | 20 | selector |
| Edit page (`#edit_segmentation`, `#edit_data`, their `.browse-button`, `#edit_save`) | 30, `prep.mjs` | `browse()` helper; `SCROLL` (Save sits below the fold at 1080 px) |
| Cell modes (`#cell_mode_centroids`, `#cell_mode_outlines`), `#cell_point_size` | 40 | selectors |
| File menu (`#navbarFileDropdown`, `a[href="/open_project"]`) | 40 | `samples()` helper; the `MENU` pose |
| Samples page (`a.project-card-link`, `#dataset-create`) | 50, 60 | `card()` helper, selectors |
| New dataset dialog (`[data-role="browse"]`, `[data-role="table"]`, `[data-act="primary"]` "Create…", `[data-act="open-dataset"]`) | 50 | selectors; the `wait` conditions |
| Dataset navigation (`.dataset-nav-count`, `.dataset-nav-strip-item[data-sample]`, `.dataset-nav-button[data-direction]`) | 70, 75, 80 | selectors; the `NAV` pose |
| Layout or size of a dialog | 10, 30, 50 | `screenPoses` (centre and zoom in page px). Measure on a draft frame. |
| Project URL names (`/sample_01` from opening a file, `/Sample_0N` from the dataset) | 20–40, 70, 75, 80 | `video.json` `url`, `prep.mjs` |

If a step takes longer (a slower scan or create), nothing changes, because the
`wait` cues cut real work. If the flow itself changes (a new confirm step, a
different review screen), add cues and re-time the take. The timing rules are in
`../../SKILL.md` section 4.

## Known issues seen while filming (app, not video)

- **Collapsed HD contrast window.** In HD, the Orion crops sometimes opened with a
  collapsed Hoechst contrast window (about 36,800–36,864), so the image drew black.
  These crops are pyramidised on import, uint16. 70, 75 and 80 set their windows in `setup`.
- **One reload on first open.** A project's first open after it is created can reload the page
  once. `prep.mjs warm` opens each viewer before it is filmed.
- **Channel names when opening a single file.** Opening an `.ome.tif` on its own
  ignores a `markers.csv` beside it, so an image without names in its OME-XML shows
  "Channel 1…N". (A folder import reads `markers.csv`.)
