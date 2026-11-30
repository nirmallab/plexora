# Analyze notebook redesign: build plan (approved 2026-11-29, "BUILD ALL")

Spec: `../review/proposal.md` (v2). Findings by id: `../review/consolidated.yaml`, with the full records in
`../review/r1/*.yaml`, `../review/r2/*.yaml` and `../review/r4/*.yaml` (grep -n "id: X").
Acceptance: `../review/principles.yaml` (`acceptance_checks`, 38 in all). Mock-ups: https://claude.ai/artifact/3YP66aNa9HqNeBvrQXJC2G.
Source for that page: the session scratchpad `checkpoint/notebook-checkpoint.html`.

## Owner decisions that override the proposal text
- D1: radios "Make a copy of the data / Use the same data", and "Overwrite (default) / Keep both as `<name>_<yymmdd>_<hhmmss>`"
  on a real clash (proposal A4).
- D2: the right sidebar is open by default. Its view cards replace the step's plot and never stack.
- D3: the dot plot on imaging only as the gated variant, "% of cells above the gate", drawn only when the sizes vary.
- D4: above ~40 features, show the top N per group (default 5), stated on the plot, with "Show all". N is adjustable in the
  right sidebar.
- D5: scatter tools collapsed behind "Select cells". A drawn label is a recorded Label cells step and carries the
  hand-drawn caveat.
- D6: "Preferred · takes longer" appears only when the project has an image. With no image the gating routes are locked
  with the reason. **New, general:** with no image, a "view image / show in tissue" button asks for the image path
  (Browse) and an optional segmentation mask, then links them to the project. Use the core's existing project
  image-link API; find it, don't invent one.
- D7: **clustering (imaging too) runs on log expression data.** If no log layer exists and the data card confirms that
  the raw layer or X holds raw data, add a log layer first (via SCIMAP Pro `pp.transform` or its equivalent; find it with
  search_functions or the registry), then cluster on it. The card names the layer. Applies to new steps
  (NEW_STEP_PARAMS).
- D8: **keep the name "Cell-cell interaction".** Its intro and reading help say that proximity is not proof of
  signalling.
- D9: as recommended. The headline leads with the effect, states the smallest p the test can reach, never says "the
  same", and uses no bootstrap CI at small n. A transformed-share parametric option comes later.
- D10: **UMAP stays seedless by default** (it is the slowest step), with a subtle warning on the step: "No seed: the
  layout will differ each run. Add a seed for a reproducible layout." The export records that no seed was set.

## Rules for every work package
- Plexora code lives in `/Users/aj/softwares/biocognia/plexora-nbreview` (branch feature/notebook-review).
- SCIMAP Pro code lives in `/Users/aj/softwares/biocognia/scimappro-nbreview` (branch feature/notebook-graph).
- SCIMAP Pro does every read, analysis and write; Plexora orchestrates (owner rule). Statistics and readers change in
  SCIMAP Pro, not in Plexora.
- Plexora code runs against the worktree's SCIMAP Pro source:
  `PYTHONPATH=/Users/aj/softwares/biocognia/scimappro-nbreview:../spatialagents/src:../spatialbridge/src:../biocognia-markers/src:../biocognia-intelligence/src`.
  Check with `python -c "import scimappro;print(scimappro.__file__)"`.
- Never install into the plexora env. The wheel is installed only at the end, with the owner's OK.
- Python is `/Users/aj/miniconda3/envs/plexora/bin/python` for Plexora. SCIMAP Pro tests use
  `/Users/aj/softwares/biocognia/scimappro/.venv/bin/python` with `PYTHONPATH` set to the worktree.
- pytest always gets `--basetemp` under the session scratchpad. Never isolate HOME. Never touch port 8000,
  `~/Library/Application Support/plexora`, `~/Documents/Plexora`, or the originals in `~/Downloads`.
- Every behaviour change gets a test. Every finding id a work package claims to fix gets a test whose name cites it.
- Client changes: bump the plugin `VERSION` and the asset tags (asset-tags agent conventions). Check in the browser over
  CDP (session scratchpad `review/cdp.mjs`, `review/instance.sh NAME PORT CODE_DIR`) on a port 88xx, and kill what you
  start. Match the mock-ups and the notebook's tokens (scimap.css). Owner copy rules: minimal wording, no salesy claims,
  no violet, the primary button is solid ink.
- Keep: one serial runner; NEW_STEP_PARAMS (new defaults for new steps only); Compare's replicate gate; the unit line;
  coexisting resolution-named labels; conservative outdating on gate change; the "does not do yet" module; agent and
  legacy notebooks start Custom.
- Commit locally on the feature branch at the end of each work package once the suite passes. Never merge, push or tag.
  Commit messages end with the Co-Authored-By line the session uses.
- Write a short report to `audit/build/WPnn.md`: what changed, tests added, what was verified live, what is left. The
  next package reads it.

## Work packages (in order; a WP may start only when the ones it depends on are committed)

| WP | Repo | Scope (proposal section) | Depends |
|---|---|---|---|
| WP00 | plexora | Revert the guided auto-advance (b33532f9, OWNER-02). Add the A0 lineage seam `server/lineage.py`, with behaviour unchanged, around `_reads/_readers/_finish/_identity/_reuse` and the 4 copies of the reader rule. Add SCHEMA_VERSION plus a `tools.migrate` hook. | – |
| WP01 | scimappro | B1-B2: public `sm.ai.existing`, `sm.ai.prerequisites`, marker resolution with closest-match suggestions (ranked candidates, ambiguity, "not a marker" for DNA and background), `marker coverage`; a public resolved-reads ledger per call (reads, writes, aliases, content stamps); registry `reads`. Version bump to 0.1.35.dev. | – |
| WP02 | scimappro | B3: reader record carries the coordinate unit and microns per unit, and the matrix kind per layer. One control-feature rule for Xenium, CosMx and MERSCOPE (stop dropping controls), with controls moved into `obsm["controls"]`. `_shouldLog` fix. | WP01 |
| WP03 | scimappro | B4-B5: tie-exact full-enumeration permutation tests with k-arm `min_p` in `tl.compareGroups` (and the region and composition tests it backs); effect measures (log share ratio vs a reference arm, Hodges-Lehmann by test inversion, AUROC and logFC for markers); no percentile bootstrap below n=5; spatialDistance label-shuffle null; SVG `controls=` floor; `pl.spatialCooccurrence` default logRatio with count-floor hatching (e<3 or o<3) and the upper triangle on symmetric graphs; dot plot area scaling, natural order and a pitch/figsize argument on both renderers; violin with no log axis over log1p; `tl.umap` records its seed or that none was set. | WP01 |
| WP04 | plexora | A1: facts from `sm.ai.facts` and the reader record (unit from the record, 3-30 µm plausibility check on all positions, matrix kind per layer, feature roles, the image column never a QC flag). The "Here is your data" card (mock-up M8) replaces Prepare's expert questions. Adoption of existing results (plan 4.5). | WP00, WP02 |
| WP05 | plexora | A2: `graph.yaml` + `graph.py` (load, validate, evaluate, recommend, matrix CLI), with a parity shim over `tools.availability`, and `test_graph_registry`. Recorded reads and tokens (SCIMAP Pro ledger + spatialbridge content stamps + result_of) inside the lineage seam. Derived Done / Out of date / Needs fixing with cause; Keep stored as accepted tokens; per-step uns keys; keys `(file, data, slot, name)`; "Switch / Keep" when a producer now writes a new name; `useGraph=False` or its own graphKey for chosen markers. | WP00, WP01, WP04 |
| WP06 | plexora | A5 pinned inputs and defaults (no drift, no self-input, replicate and group column pre-filled and confirmed), D7 clustering on the log layer (create it when raw is confirmed), D10 seedless UMAP warning, A11 agent API fields (state, cause, copy/same, confirm). | WP05 |
| WP07 | plexora | A3: two-phase commit on the spatialbridge workspace (keep_current, pending `writing:<run>`, commit), startup reconcile and restore, stamp checks in reuse, figure cache, export and make_current, kept versions including layers and graphs. | WP05 |
| WP08 | plexora | A4: working files per D1. Eager copy with a fresh bridge id; Overwrite/Keep both only on a real clash; Keep both as a sibling step; the import as run 0; a file-level registry of readers and writers checked before delete, restore and undo; Run all reserves the file; context-level sample and gate revisions; overlays and selections by cell identity. Server and client radios (mock-up M7). | WP07 |
| WP09 | plexora | A6 pseudo-steps Label cells and Sample details (writes every data object), Regions as the only writer of regions, Across radii recorded, gate thresholds stored with the run. A10: atomic enqueue, cached figures without the runner, Cancel in Prepare, clean shutdown, document revision on every op and Run (conflicts reload the form). | WP07 |
| WP10 | plexora | A7 results contract and one headline generator (effect first, p as a gate, unit in words, data-derived thresholds, hand-drawn caveat, D9), using WP03. | WP03, WP06 |
| WP11 | plexora | A8: view predicates and one view-spec resolver (markers, layer, natural order, colours, labels) shared by page, Figure Builder and export. `views.primary` returns one panel (small multiples for Top markers, OWNER-04). D3 gated dot plot. D4 top N with a sidebar control. No heatmap gaps (OWNER-06). Fix PRINCIPLES-03/11/12/13 and INTERPRETATION-03/04/06/08. | WP10 |
| WP12 | plexora | A9a: the script is the stored effective calls (dtype cast, labels, sample metadata, outdated runs commented, seed note). Import remaps step ids and data paths. Round-trip test per tool. | WP09 |
| WP13 | plexora | C5: generalise scimapEmbed into one WebGL scatter for any coordinate pair. Every tissue map, the PCA and UMAP use it: all cells, "Select cells" tools, a colour-by chip and image picker on the plot, a µm scale bar, y down, equal aspect, a legend column. Lasso writes a Label cells run. Then A9b: figure export from the view spec (fixes OWNER-01). | WP11, WP12 |
| WP14 | plexora | C1 lexicon and state words, C2 availability row (reasons plus the unlocking step; not-for-this-data fold), C8 messages (errors on the step, Run all list, focus-trapping dialogs, delete undo, segmented help), C9 forms (plain labels, Seed and methods under More settings, auto-value sources). | WP06 |
| WP15 | plexora | C3 guided: the Next block with a computed check line and inline growth from the click (mock-up M3); Cell types route cards (M4, D6); the final summary card. The Subset file keeps `.raw` and the layers (or reads the parent) so later steps run on quality-filtered cells (BEGINNER-R4-10, in subsetstep.py). D6: the no-image "link an image and mask" prompt. **C4 (Match markers M5, Automatic cell types M6, per-marker gate status BEGINNER-22) moved to the Cell Type Builder session (branch feature/cell-type-builder, agreed 2026-11-29): do not build it here, and leave the Cell types step client (strictEditor/rulesEditor), scimapData.js, phenostep.py and the /celltypes/tree and /celltypes/match routes alone.** | WP14, WP01 |
| WP16 | plexora | C6: right sidebar open by default, cards replace the plot (D2); the inspector follows the chosen step. C7: How to read this as a side panel, from `guides/reading/<family>.yaml` seeded from `review/r1/biologist.yaml` reading_drafts. C10: project switcher. | WP11 |
| WP17 | plexora | D: Check quality per image (MAD, perSample) plus an image-level check; ST transcript and control fraction; "Leave flagged out" by reason with a per-type report; the multi-image "clusters follow images" disclosure (no integration offer); an on-demand stability check with a permuted-marker null. Interaction count floor and stats wiring (A7 parts not done in WP10). | WP10 |
| WP18 | both | Validation: the full suites, a test per finding class, the 38 principle acceptance checks as tests or CDP checks, CDP walks per modality (imaging single, cohort, Xenium; Visium HD if feasible) at 1440 and 1100 px, screenshots beside the mock-ups. Then the 8-agent re-review on the rebuilt app in two batches, and fixes for every new P0/P1. | all |

## Carry-overs found during the build (the named package owns each)
- WP13: a second Label cells call on an existing column with a different label replaced the first label (16 "picked"
  cells became NaN; seen live in WP10). Add a test, and fix it with the lasso work. Label writes also still run on the
  request thread, not the runner (WP09 left).
- WP13: a typed name equal to a layer or obsm key is not clash-checked (WP08 left).
- WP11: the Across radii hint says px on µm data; view titles, axes and sidebar views need sign and unit checks (WP09/WP10 left).
- WP14: no cost estimate before a run with distance shuffles (WP10 left); PRINCIPLES-25's flagged-cell count on the step card (WP06 left).
- WP17: interaction across images (a cross-image test), BH over K(K+1)/2 pairs in sp.spatialCooccurrence, the dropped
  regions list for Cell types by region (QA-DATA-20) (WP10 left).
- WP18: a file-lock audit of plugin readers (results._open, palette._read, embedding readers, on-demand summaries) and
  core anndata_adapter.load_table; a real kill during a long streamed write (Xenium); the cohort walk must see Compare's
  confirm strip and headline, D7's log-layer creation on raw data, and the shared-Prepare question.

- WP14, WP16, WP17: the Cell Type Builder branch owns the Cell types step client (strictEditor/rulesEditor in
  scimapCells.js), scimapData.js, new scimapSheet.js/scimapBuilder.js, .sm-ctb-*/.sm-sheet CSS, phenostep.py and the
  /celltypes/tree and /celltypes/match routes. Touch them only for the shared word map (C1); say so in the report.
- WP17: SCIMAP Pro fails on small data. Cell-cell interaction on synth (64 cells) raised "No objects to concatenate"
  (radius and knn), and Neighborhoods raised "Length of values (0) does not match length of index (64)" (WP06/WP16
  live). Reproduce, fix in SCIMAP Pro (scimappro-nbreview, version note) or refuse with a plain reason before the run.
- WP18: the builder branch (feature/cell-type-builder) merges back first, bringing main's 3 custom-workflows commits;
  validate that merged state. OWNER-03's per-step illustration and "Don't show intros" switch, scroll-following sidebar
  (BEGINNER-R4-14) and per-step Notes card are not built (WP15/WP16 left): list them in the final report as not done.

## WP18 split (2026-11-30, after the Cell Type Builder merge d8596c4c)
| WP | Repo | Scope | Depends |
|---|---|---|---|
| WP18a | plexora | Validation as code. (1) The 38 `acceptance_checks` in `../review/principles.yaml`: each becomes a test in `tests/test_acceptance.py` (named by its id) or, when only a browser can check it, a step in a CDP script `audit/build/acceptance_cdp.mjs` whose results are written to `audit/build/WP18a-acceptance.md` (id, how checked, pass/fail, screenshot). (2) Every WP18 carry-over above: the file-lock audit (route every reader of a runner-written .h5ad through `working.reading`/`read_lock`, including core `anndata_adapter.load_table` if a seam exists without editing core behaviour; else list it), a real SIGTERM during a long Xenium step (instance only), and the cohort/Xenium walk items (Compare confirm strip and headline, D7 log layer on raw data, shared-Prepare question, µm scale bar, y-down against the viewer). (3) Viewer-route progress for Cell types: "12 of 14 markers gated", Done only when every matched marker has a gate, from `gates.marker_status(document)` and the step's `params.matches` ("" or "not" = set aside). (4) CDP walks per modality (imaging single = synth/tonsil, cohort = Tonsil cohort, Xenium; Visium HD if it loads in under 10 min) at 1440 and 1100 px, guided and custom, with the Cell Type Builder route, screenshots in `review/shots/wp18a/` named after the mock-up they match (M1-M14). Fix what fails if it is small and in scope; list the rest. | d8596c4c |
| WP18b | both | Re-review on the rebuilt app (script `notebook-rereview.js`), then fixes for every new or still-open P0/P1 as WP21+ rows. | WP18a, WP20 |

## WP19 (owner request 2026-11-30: "simple to understand, do it for all"; no mock-up approval needed)
| WP | Repo | Scope | Depends |
|---|---|---|---|
| WP19 | plexora | **"In your result"** in the How to read this section: 3-5 short sentences generated from the numbers behind the plot on screen, for EVERY view family (heatmap, dot plot, violin, bars/sizes, composition, tissue map scatter, UMAP/PCA, top markers, ranking, interaction heatmap, distance, neighborhoods, region enrichment, SVG, compare, quality, stability). Deterministic templates in `server/reading.py` (no AI), fed by `results.summarize` and the view spec of the panel shown; they follow the view card, image and top-N choice, and refresh with the figure (cached with it). Plain words a beginner reads at once: name the group, the marker and the number ("CD20 is highest in cluster 3"; "B cells sit next to T cells 1.8x more than by chance, in 3 of 3 images"); no jargon (no z-score, log ratio, AUROC in the sentence; put the measure's plain name, and the technical name in a tip). Each sentence is tagged Computed or Could mean (hypothesis), with WP10's rules: p only when reachable, the unit, proximity is not signalling, hand-drawn groups describe only, tiny groups called out. Hovering a sentence highlights the group, pair or image it names on the plot (scatter, heatmap row/column, bar). Included in the HTML report export. Tests: one per family on synthetic results (sentence content, tags, no jargon list, numbers match the summary). CDP check per family on tonsil, cohort and Xenium. | WP18a, re-review fixes |

## WP20 (owner request 2026-11-30: "in gate on data, use biocognia-markers if there are matches to set pairs upfront in the biplot, generally anti-correlated markers"; no mock-up approval needed)
| WP | Repo | Scope | Depends |
|---|---|---|---|
| WP20 | both | **Marker-graph pairs for the Gate (data) biplot.** SCIMAP Pro: public `sm.ai.gatePairs(data, *, matches=None, layer=None, limit=3)` (registry + curated.yaml + CHANGELOG), built on `sm.ai.matchMarkers` and the marker graph's `exclusive` edges (`Graph.exclusive_of`, family-level, confidence moderate or better) in biocognia-markers: for each channel that matches a marker, the panel channels whose markers mark lineages that never overlap (CD3/CD20, CD4/CD8, CD45/PanCK, CD31/SOX10 ...), ranked by edge confidence then by lineage breadth; each pair carries `{a, b, why: "T cells and B cells don't overlap", source: "marker graph", confidence}`. Channels with no match, or with no exclusive partner in the panel, get none (no fallback guessed from the data). Uses the step's confirmed `params.matches` from the Cell types/Match markers step when present (same `{channel: marker}` map, "" or "not" set aside), else `matchMarkers` rows with status `matched` only. Plexora: `gatestep` setup sends `pairs: {channel: [partner rows]}` through scimappro (guarded by `install.supports`; absent → today's behaviour). Client `scimapGate.js`: when the person has not chosen markerB, it defaults to the first partner of the X marker, and changing X re-picks the partner unless Y was chosen by hand; the biplot's Y list puts the suggested partners first under "Usually separate from <X>"; one quiet line under the plot: "CD20 vs CD3: these mark cells that don't overlap, so positives should sit in two corners." Cells in the both-positive corner beyond a small share get a plain note ("12% are positive for both: check the gates or segmentation"), Computed. Tests: SCIMAP Pro (pairs on a synthetic panel with CD3/CD20/CD4/CD8/PanCK/DAPI, no pair for DAPI or unmatched, matches override); Plexora (setup carries pairs, default Y follows X, a hand-picked Y is kept, no pairs → old default). CDP check on tonsil (CD3 vs CD20 shown first) and the synth panel. | WP18a |

**WP20 also (owner request 2026-11-30):** the left sidebar's foot (`.sm-side-foot` in `scimapWorkspace.js`, today the SCIMAP Pro mark and name) reads "Powered by" in small muted text before the mark and "SCIMAP Pro", on one line, in light and dark, with the sidebar open; nothing new when it is collapsed. Check at 1440 and 1100 px.
