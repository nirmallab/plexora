# WP18a: validation as code

Not committed (the task said do not commit). Plugin `VERSION` = `20261130_wp18a_acceptance`. `FIGURE_VERSION` 25 -> 26,
so cached figures are drawn once more with the new notes, orders and axis titles. Plexora only; SCIMAP Pro was not
changed.

The per-check table is in `WP18a-acceptance.md`: **35 of 38 checks pass, 3 fail.** The 3 failing ones are strict
xfails, each with its reason.

## What changed

### 1. The acceptance checks
- New `tests/test_acceptance.py`:
  - a test for each of PR-1.1 … PR-6.5, named `test_pr_<k>_<n>_…`;
  - the WP18 carry-overs (file-lock audit, viewer progress);
  - PR-7.3's server half.
- The module builds two notebooks once, over the page's routes, with the real SCIMAP Pro:
  - one image, 3,000 cells;
  - three images with `patient` and a file label column `annot`, 12 clusters.
- It points `PLEXORA_DATA_PATH` at a module root itself, because the suite's autouse fixture is per test.
- New `audit/build/acceptance_cdp.mjs`: PR-7.1-7.5 and the walk screenshots, at 1440 and 1100 px.

Fixes found by the checks (each covered by its check's test):
- **PR-1.1 / PR-4.1, natural order in the call itself.**
  - Heatmap: `orderRow`, when the installed SCIMAP Pro has it.
  - Bar views (Sizes, the composition views, the new Cells of each kind): `orderXAxis`/`orderYAxis` (`views._order`).
  - Before this, the SVG download and the page's Sizes bars ran 0, 1, 10, 11, 2, …
- **PR-3.1, violin.** It opens on the step's top marker of each group, up to 3, picked by `figures._picked_spread`
  with the heatmap's `top_markers`. Before, it opened on the first 3 markers of the panel. The title names them, and
  the violin view no longer declares default markers.
- **PR-3.2, pooling note.** On a dataset, a plot whose note does not already say how it treats the images gets one
  (`figures._pooling_note`): image by image; one image (X) of N; the mean of the N images' medians or scores; or the
  cells of N images pooled.
- **PR-3.3:** Top markers' Group picker is on the plot bar (`quick`).
- **PR-4.4:** a drill action is listed only when it opens a view this step offers. The heatmap's "as violins" action
  on Find markers drew an error.
- **PR-4.6:** an axis whose categories are the images is titled "Image" (`figures._image_axes`). This was the
  per-image interaction matrix's "Neighbour phenotype", PRINCIPLES-14.
- **PR-5.1, one image.**
  - Composition opens on a new view, "Cells of each kind": a bar per kind, no legend. Its reading help is in
    `guides/reading/composition.yaml`.
  - Check quality opens on its tissue map (`views.ONE_IMAGE`).
- **PR-5.4:** a Top markers table column that holds one value on every row is dropped (`results._drop_constant`).
  These were "% of group" = 100 and "% difference" = 0 on imaging.
- **PR-5.6:**
  - `headlines.share_text`: "24 cells (<0.1%)", used for the Clustering headline's smallest group.
  - The page's `pct()` never shows 0.0% for a share above zero.
- **PR-2.3:** with no nuclear stain because Prepare left DNA1 out, the quality headline says "no faint-nucleus check:
  DNA1 left out at Prepare" (`tools.nuclear_left_out`, `checks.no_stain`).
- **PR-6.1:** Compare's proposal never picks a column named for the unit (patient, donor, subject, …) as the thing to
  compare (`tools._UNIT_NAME`).
- **PR-6.2:** the Nuclear stain field offers only DNA/DAPI/Hoechst-like channels. With none, it says why (`field.empty`
  in `scimapCells.js`).
- **PR-6.3:** label columns that came with the data are marked "· from the file" in the pickers (`tools.file_columns`,
  the cell's `from_file`).
- **PR-6.4:**
  - A new step with a Radius field starts at 2 × the median spacing Prepare measured (`tools.derived_radius`, in
    `add_cell` only; steps made before are unchanged).
  - Radius and Nearest carry one line on what the value means here (`tools.field_notes`, the cell's `field_notes`).
    Live on the Tonsil cohort: "Cells are 12 px apart here (median nearest cell); 23 px reaches about 3 cells around
    each."
- **PR-7.3:** a notebook with no mode chosen but finished steps (made by an agent or a script) opens as Custom.
  `workflow.view` does this, so "How would you like to work?" no longer covers its results (PRINCIPLES-23).

### 2. The WP18 carry-overs
- **File-lock audit.** `test_wp18_file_lock_audit_every_read_of_the_working_file_holds_its_lock` watches every open of
  the working file (`h5py.File.__init__`, `anndata.read_h5ad`). It drives about 40 read routes (view, plan, data, card,
  dataview, embedding coords/identity/colour, gate values/GMM/setup, colours, history, results, figures, draw, SVG
  export, export script, celltypes markers) plus a run with its summary and figures. Six unlocked readers were found
  and now hold the lock:
  - `notebooks._drawn` (every page figure on the runner);
  - `figure_file` (downloads, Across radii);
  - `color_codes` (`results.scatter`);
  - `_summary` (`results.summarize`, e.g. Cell composition's `scimappro_data`);
  - `_lineage_of` (`lineage.record`'s ledger read);
  - `gatestep.setup`'s `hl.syncFromViewer`, taken before the GMM lock; nothing takes them in the other order.

  `results._open`, `palette._read` and the embedding readers were already under a lock on every route driven.
- **Core `anndata_adapter.load_table`: not done.** No seam: the core opens the file in `AnndataAdapter._open_group`
  with no hook. Taking the plugin's lock there needs a core change, or a runtime patch of core, which the rule rules
  out.
- **A real SIGTERM during a long Xenium step (instance only).**
  - Xenium (247,636 cells; normalize, then k-means k=12, about 20 s). The server was killed twice, at 14 s and at
    19 s.
  - Each time: "A SCIMAP step was still running at quit; leaving without waiting for it."
  - After a restart, the step reads Failed, "Plexora was closed while this step ran." (`interrupted`). The earlier
    k-means k=8 result and headline are intact, and the file opens (247,636 cells). No partial `kmeans_k12` column
    is left.
  - Whether either kill landed inside the streamed write itself cannot be told from outside.
- **Cohort and Xenium walk items** (instance `wp18a`, worktree SCIMAP Pro):
  - **Compare's confirm strip:** "Compare arm, counting each imageid once. Confirm". It does not propose `patient`.
  - **Compare's headline:** not seen. Compare was not run, because the 3-image cohort has one image per arm value
    for A.
  - **D7:** cohort clustering reads "Matrix log". The cohort's X is already log, so the log-layer creation on raw data
    was not exercised live.
  - **Shared-Prepare question:** the D1 radios ("Make a copy of the data / Use the same data") open on a second
    synth notebook.
  - **µm scale bar:** "2000 µm" is drawn on the Xenium tissue map (read from the canvas).
  - **y-down against the viewer:** not compared.

### 3. Viewer-route progress for Cell types
- `gates.progress(document, work)`: from `gates.marker_status`, it reads "12 of 14 markers gated". It counts the
  working file's markers (Prepare's drops left out), minus the channels the Cell types step's `params.matches` set
  aside ("" or "not"). A marker counts only when it is gated in every project.
- The guide condition `gates: {all: true}` (`guide._Ctx.gate_progress`) is the viewer route's `done_when` in
  `guides/modules/gating.yaml`. It was `min: 1`, so the route was Done at the first gate.
- The route card shows the count (`.sm-wf-route-progress`; warn ink, ok ink when done).
- Live on synth: "0 of 1 markers gated" (M4-routes).

### 4. Walks
These are the `acceptance_cdp.mjs` runs at 1440 and 1100. Screenshots are in the scratchpad, `review/shots/wp18a/`:
- **synth, custom:** M1-steps, M14-error-on-step, M12-headline-cluster, M11-interaction.
- **synth, guided:** M4-routes, with the cards drawn by `ScimapWorkflow.routeCards`.
- **Tonsil cohort:** M8-data-card, M3-compare-confirm, M7-interaction-form, M12-cohort-cluster.
- **Xenium:** M9-xenium.

At both widths there were no console errors and no horizontal scroll. I looked at M1, M4 (both widths) and M9.

## Tests
- `tests/test_acceptance.py`:
  - 38 tests in all: 35 pass, 3 strict xfail (PR-4.4's SCIMAP Pro subset, PR-5.3, PR-6.5);
  - besides the check tests: `test_wp18_file_lock_audit_…`, `test_wp18a_viewer_route_counts_gated_markers_…` and
    `test_pr_7_3_…`.
  - The module takes about 40 s.
- Updated: `test_quality_checks.py`, where nuclear choices are now `["DNA1", "DNA2"]` (PR-6.2).
- Full plugin run (scimap tests, `test_plugins`, `test_mcp_profiles`, `test_icon_names`): **623 passed, 10 skipped,
  3 xfailed, 0 failed** (204 s). `node --check` passes on the 3 changed JS files.

## Live check
- Instance `wp18a` on port 8858, with the worktree's SCIMAP Pro.
- The Xenium results went to the instance folder (`set_results_dir`); nothing was written beside the originals in
  ~/Downloads.
- Instance and Chrome were stopped afterwards.
- CDP summary: every check passed (PR-7.1-7.5, route count, Compare strip, radius line, µm bar, no overflow at 1440
  and 1100).

## Left
- **PR-5.3, contrast.** SCIMAP Pro's `pl._theme` palettes (Okabe-Ito #F0E442, #E69F00, #56B4E9; Vega 20 pastels) are
  below 3:1 on white. The fix belongs in SCIMAP Pro, and it changes every figure's colours: an owner call.
- **PR-6.5, pixel size.** Asking about an unknown or differing pixel size before a distance step contradicts the
  approved data card ("nothing is asked unless uncertain"; `test_data_card` pins it). Needs the owner's word.
- **PR-4.4, per-image interaction.** SCIMAP Pro's `pl.spatialCooccurrence(summarizePlot=False, subsetPhenotype=…)`
  intersects a MultiIndex with a flat list. The per-image interaction matrix's "Only from X" and the matrix's "… in
  each image" action draw an error. It is a one-line fix in `scimappro/pl/spatialCooccurrence.py:335`, in SCIMAP Pro.
- **PR-1.3, writes from outside.** A write to the .h5ad from outside Plexora is not detected (note 1 in
  WP18a-acceptance.md).
- **Partial browser checks.** PR-7.1 forced only a refused step (not a failed export, Run all with a blocked step, or
  a Compute failure). PR-7.5 measured fold only.
- **Lock audit gaps.** Core `anndata_adapter.load_table` (no seam). The audit covers the routes listed; the
  sheet/builder POST routes (`celltypes/tree`, `celltypes/check`, `/text`, `/read`) were not driven.
- **Walk gaps.**
  - Visium HD was not walked.
  - y-down was not compared against the viewer.
  - D7's log-layer creation was not seen live: the cohort's X is already log.
  - Compare's headline needs a cohort with replicates per arm.
  - The guided Next block did not show the route cards inline after Prepare on synth; Quality was skipped and the
    cards were drawn by the component. Worth a look in WP18b.
  - The Cell Type Builder route was not walked step by step.
- **Not done in WP15/WP16, as the plan asks:** OWNER-03's per-step illustration and "Don't show intros" switch,
  scroll-following sidebar (BEGINNER-R4-14), per-step Notes card.
- **Seen, not changed:**
  - `working.py` defines `class reading` twice. The first, the runner-thread version, is dead: the second shadows it.
  - `audit/.gitignore` has an uncommitted `review/r5/*/` line that this package did not write, probably another
    session's.
