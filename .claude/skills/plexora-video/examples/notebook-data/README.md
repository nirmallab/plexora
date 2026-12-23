# Notebook data loading (narrated tutorial): "Load your data into the notebook"

Video 2 of the notebook series (video 1 is `../notebook-tour`). This folder rebuilds it from nothing
with the skill's kit (`../../kit`). Re-run it after a UI change. When a control moves, fix its
selector in `ui.js` or in the take's storyboard.

```bash
PLEXORA_DEMO_ORION=<Orion tutorial bundle> PLEXORA_DEMO_TONSIL=<CODEX tonsil folder (cells.csv)> \
PLEXORA_DEMO_H5AD=<scimappro example_data/adata_scimap.h5ad> PLEXORA_DEMO_XENIUM=<Xenium ovarian outs> \
PLEXORA_PYTHON=<plexora env python> \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only
  bash build.sh <work dir> --from 45-h5ad        # resume a stopped build at a take
  bash build.sh <work dir> --only 80-later       # re-record on the current server state, then join
```

The output goes in the work dir: `Plexora-Notebook-Data-1080p.mp4`, a `-720p.mp4` send copy, and a
`.vtt` of the narration. A draft takes ~45 min, the final ~65 min (the opening scene alone ~5 min at DSF 3).

- The scratch server is on port 8791 (`PV_PORT`), HOME is `<work>/home`, and the licences are a copy in
  `<work>/lic` (`serve.sh`; SKILL.md section 6). Every build empties the data root and HOME.
- The demo folder is `/Users/Shared/PlexoraNotebookData` (`PLEXORA_DEMO_DIR`, made by
  `build_demo_data.sh`, all copies): `CRC/Sample_01..03.csv` (Orion C06, C27, C37),
  `Tonsil/tonsil.csv`, `AnnData/example.h5ad`, `SpatialData/ovarian_xenium.zarr`,
  `Images/Sample_01.ome.tif`. Results folders are written beside them, and the .h5ad is written
  into in place, so never point it at originals.
- The data root is `/Users/Shared/PlexoraNotebookDataProjects` (`PV_DATA_ROOT`).
- `ovarian_xenium.zarr` is made once by `make_spatialdata.py` from the public 10x Xenium ovarian
  run (`cell_feature_matrix.h5` + `cells.parquet`): the cells in x 3500-5500, y 2300-3500 µm
  (23,644), the 480 gene-expression features as raw counts, obs with the cell's centroid, area and
  counts, `obsm["spatial"]`, written with `spatialdata` as a table-only store. Opening one needs a
  SCIMAP Pro licence.

## Story

CSV and AnnData are two tracks, said in the intro, drawn under steps 2 and 3 of the roadmap, and
in their step cards. The CSV track walks every page; its key point is Columns: a CSV is only
columns, so the user sorts markers from metadata.

| Take | Chapter | What happens | Voice |
|---|---|---|---|
| 00-intro | (scene) | The title over the three crops' cells, then the five steps; "you sort the columns" under A CSV table, ".h5ad · .zarr: the file says" under An AnnData file. | a01-a02 |
| 10-home | 1 The start page | Plexora's home; Tools → Single-cell analysis pressed. | b01 |
| 12-start | 1 | The start page: the path field, Browse, File/Folder, the formats, the two kinds (caption), Already in Plexora, Recent. | b02-b06 |
| 15-found | 2 A CSV table | The CRC folder's path typed; Found: 3 tables, the dataset name; Sample_03 unticked and ticked; Create dataset notebook pressed. | c01-c03 |
| 20-data | 2 | The setup opens on Columns; Data. Projects and status; Sample_03 removed, Undo; Add projects, Add another table; Sample details: a column "crop" filled C06/C27/C37. | c04, c06-c10 |
| 25-columns | 2 | Columns: the two bins and why; Area moved to Markers and back (Undo); Reset; the mapping, Detected; Image ID's menu; pixel size 0.325; Next. | d01-d10 |
| 30-preprocess | 2 | Results folder, Markers, Marker names, Rename, DNA/AF left out, log1p. | e01-e03, e05-e06 |
| 35-pieces | 2 | Tissue pieces on the public CODEX tonsil (two pieces): the map, Separate / Not separate / Pieces of one sample, the fragments. | f01-f06 |
| 40-review | 2 | Review: Edit (Markers) → breadcrumb → Cancel; Output, Images; Prepare data (real); the chooser, Custom. | g01-g05 |
| 45-h5ad | 3 An AnnData file | The .h5ad's path; Found: AnnData, "becomes a project"; Create notebook pressed. | h01-h02 |
| 50-h5ad-setup | 3 | The notebook opens on its steps; Prepare data → setup on Columns: What the file says, X/Y/Image ID; Preprocess (read as it is); Review: written into this file; Prepare data (real). | h03-h07 |
| 55-zarr | 3 | The .zarr's path; Found: SpatialData, 23,644 cells, 480 columns; Create notebook pressed. | i01-i02 |
| 60-zarr-setup | 3 | Columns (positions and images only), Next, Next, Prepare data (real). | i03 |
| 65-open | 4 Already in Plexora | Open project's menu, Open dataset's menu, Recent, All notebooks; Open dataset → CRC pressed. | j01-j02 |
| 70-newanalysis | 4 | New analysis: Make a copy / Use the same data, Continue; Custom; "the setup keeps your answers". | j03-j04 |
| 75-image | 4 | An image path: "not a cell table", Import… (real: Import sample), Escape. | j05 |
| 80-later | 5 Change it later | Data settings (Cancel); the step menu's Settings: the setup on Review; close. | k01-k02 |
| 90-end | (scene) | "Choose the data, sort its columns, and prepare." Then the logo card. | z01 |

Chapter boundaries are where a per-tool guide could start (`video.start`): the start page, the CSV
track and each of its pages, the AnnData track, Already in Plexora, Change it later.

## State between takes

`build.sh` runs the app takes in order on one fresh server. A press that opens another page
(Create notebook, Open dataset → CRC) is not sent; `prep.mjs` does what it does:

- `warm` before 10.
- `tables crc CRC <3 csv>` before 20 (what 15's press makes).
- `tables ton - tonsil.csv` and `visit ton pieces` before 35.
- `visit crc review` before 40 (the Nexts 30 does not press).
- `tables h5 - example.h5ad` before 50; `tables zarr - ovarian_xenium.zarr` and `mode zarr custom` before 60.
- `newctx nb2 crc` before 70 (Open dataset at `?new=1`: a new notebook on the dataset).

`stage_take.sh` puts the notebook ids (`ids.json`) into each `video.json` as `@CRC@`, `@TON@`,
`@H5@`, `@ZARR@`, `@NB2@`.

## UI the takes use (`ui.js`)

- **Start page** (`scimapStart.js`): `input.sm-start-input`, `.sm-start-field`, `button.sm-start-browse`,
  `p.sm-start-formats`, `.sm-start-alt` (Open project / Open dataset / Create dataset),
  `section.sm-start-recent`, `button.sm-start-link` (All notebooks), `.sm-start-found` with
  `label.sm-start-table` rows (their tick is the first child), `.sm-start-name-row`,
  `.sm-start-found-foot .sm-btn-primary` (Create…), `.sm-start-note` (an image: Import…).
- **Setup** (`scimapSetup.js`): `[data-guide="setup.step:<id>"]` (`aria-current="step"` on the page shown),
  `ol.sm-setup-steps`, `button.sm-setup-go` (Next / Prepare data), `.sm-setup-crumbs` (editing from Review),
  `button.sm-setup-x`, `main.sm-setup` scrolls (not the window).
  - Data: `.sm-setup-prow[data-project] .sm-setup-ptext` (select), `.sm-setup-pickbar button.is-danger`
    (Remove), the toast's Undo, `button.sm-setup-addbtn`, `[data-guide="setup.step:samples"]`,
    `.sm-setup-samples`, `input.sm-meta-col`, `input.sm-meta-cell[data-r][data-c]`.
  - Columns (`scimapColumns.js`): `.sm-cb-map`, `.sm-cb-field[data-role]`, `.sm-cb-detected`,
    `section.sm-cb-pane.is-markers|is-metadata`, `.sm-cb-item[data-col]` (pointerdown selects),
    `button.sm-cb-arrow[aria-label^='Move the selected metadata']`, Undo/Reset, `.is-pixel input`.
  - Preprocess: `.sm-kit-row` found by its first text (`row(title)`).
  - Tissue pieces (`scimapPieces.js`): `.is-pieces`, `button.sm-qr-cyc-opt`.
  - Review: `.is-summary`, `.sm-setup-sum-row`, `button.sm-setup-edit`, `section.sm-kit-card` "Output", `.is-images`.
- **Notebook**: `button.sm-mode-card[data-mode]` (chooser), `button.sm-data-settings`, the step menu
  (`.sm-cell-head button[aria-label='Step menu']`) and its Settings.

## Traps found while filming

- **A CSV opens the setup; an .h5ad next to its results folder opens the notebook.** The AnnData is used in
  place, so it has a working file before Prepare; its Prepare step's own button opens the setup.
- **A fresh browser profile opens the setup on Columns** (the page shown is kept in sessionStorage).
  Each take opens its page in `setup()` (`openStep`).
- **The first-time chooser opens when the setup closes, or not, by a race** (the view's workflow mode may
  not be read yet). It came after 60's Prepare in one render and not in another. A take that does not
  film it has it answered first (`prep.mjs mode`); 70 films it on page load, where it always shows.
- **Tissue pieces needs well-separated tissue.** The IMC mosaic's ROIs sit too close (SCIMAP Pro finds one
  piece); the CODEX tonsil gives two. The step also shows, briefly, while the early look re-runs after
  the data changes (removing a project).
- **Undo re-adds a removed project at the end**, so remove the last one on film.
- **Camera vs HUD.** The HUD sits bottom-left. A setup view zoomed past ~1.45, or centred right of
  x≈850, slides page content under it; full-width setup poses are `[830, y, 1.4]`.
- **The data root and demo folder are emptied by every build**; the .h5ad copy is rewritten by Prepare.

The shipped final (2026-12-23, 7:46) is one `--final` build, with 20-data and 60-zarr-setup
re-rendered afterwards on a fresh server (demo data, `serve.sh`, then the same prep as `before()`),
for a hold until the sample sheet has saved and the chooser answered first, then joined with
`join.py`. Chapter starts in it: the start page 0:15, a CSV table 0:54 (Data 1:19, Columns 2:04,
Preprocess 3:28, Tissue pieces 4:07, Review 4:44), an AnnData file 5:14 (SpatialData 6:09),
already in Plexora 6:32, change it later 7:19.
