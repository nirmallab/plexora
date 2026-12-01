## architecture
- ARCHITECTURE-01 [P0] (staleness / reuse (non-obs dependencies)) Rebuilding the neighbour graph (PCA & neighbours) never outdates Clustering/UMAP, and a rerun of Clustering silently "reuses" a result computed on the old graph
  ev: Code: tools.effective gives pca label=None and inputs={} (tools.py:1030,1042); cluster/umap read the graph (useGraph=True) but record no input (tools.py:861-879, inputs only {"source"} at 851). _reads() only sees obs column names in effective.inputs plus displ
  fix: Give every run a read set of typed tokens, not just obs labels: obs:<col>, layers:<name>, obsm:<key>, obsp:<key>, uns:<key>. Tools declare reads/gives (tools.TO
- ARCHITECTURE-02 [P0] (shared working file across notebooks) Two notebooks on one project share one working .h5ad; the second notebook's Prepare wipes the first notebook's results while the first still shows them as done
  ev: Code: working.target() names the file <results_dir>/<context name>.h5ad (working.py:211-230); create() picks the same default results_dir and adopts an existing file ("reused": True, notebooks.py:54-64); working.prepare() replaces it with os.replace (working.p
  fix: One owner per working file. Either (a) give each notebook its own file (<results_dir>/<notebook slug>/<context>.h5ad; the in-place AnnData mode can stay shared 
- ARCHITECTURE-03 [P0] (reuse / caches trust the document, not the file) _reuse answers "the working file already holds it" without looking; summaries are cached by run_id forever -> loop of "Run the step again" that never recomputes
  ev: Code: _reuse(): if the matching kept version is the current run and the cell is not stale, source=match and nothing is checked or restored (notebooks.py:1982-1984). summary() returns store.get_result(run_id) whenever cached (notebooks.py:1527-1530); figures ar
  fix: Verify before trusting: in _reuse, when source==current, check that every spec in versions.specs_of(run) is present in the file and that its ledger entry (uns/s
- ARCHITECTURE-04 [P0] (versions / make current) Make current restores an old version computed on an older upstream result and shows it as done (stale cleared), although its own inputs_at says otherwise
  ev: Code: make_current() sets c["run"]=run, c["stale"]=None and only outdates readers of this step (notebooks.py:2157-2172); it never compares the restored run's inputs_at/identity with the current producers (recorded at notebooks.py:1021, 1938-1948). Observed (ex
  fix: After a restore (and after a reuse from an older version) re-derive the state from the read tokens: for each token in the restored run's reads, compare its reco
- ARCHITECTURE-05 [P0] (versions / layers not kept) Kept versions save only obs/obsm/uns; a Normalize rerun "reuses v1" while the log layer still holds the other version's values, and no layer reader (PCA, Clustering, UMAP) is ever outdated
  ev: Code: versions.save copies obs, obsm and uns specs only (versions.py:127-145) -- layers/obsp/varm are silently skipped -- but is_saved() is just "manifest.json exists" (versions.py:60-61), so _reuse/make_current treat the version as restorable (notebooks.py:19
  fix: (1) is_saved must mean "every spec of specs_of(run) is in the version folder"; save layers (and obsp graphs) as zarr/npz or refuse reuse for runs whose outputs 
- ARCHITECTURE-06 [P1] (concurrency / run queue) The "already queued" guard is not atomic; concurrent Run requests queue the same step several times with the same version stamp
  ev: Code: run_cell() checks _busy() (runner.find) then computes the version stamp from _versions(), then store.mutate(mark), then runner.submit (notebooks.py:792-847) -- no lock spans check..submit, and Flask serves requests on threads. Observed (expR.json): 4 par
  fix: Take a per-notebook lock (or do the busy check inside store.mutate's critical section and set cell.job_id atomically, refusing if job_id names a live job). Allo
- ARCHITECTURE-07 [P1] (partial writes / failed and cancelled reruns) Multi-call steps flush each call separately; a failure or cancel after the first call leaves new layers/graphs in the file while the card keeps showing the previous result as current
  ev: Code: _execute runs effective.before, the main call and effective.after as separate adapter.execute calls (notebooks.py:1085-1117); each in-memory call flushes its own sections at the end (adapter.py:395-400). A failure or Cancelled between calls goes to _fini
  fix: Make a step's writes transactional: run all calls on one opened handle and flush once at the end (the in-memory path already holds the table), or snapshot the s
- ARCHITECTURE-08 [P1] (viewer regions -> notebook) A step that reads region columns silently rewrites them (Regions calls run "first") without a Regions run record, so the Regions step and the other region readers never learn the column changed
  ev: Code: _effective_now prepends _regions_first() calls to the reader's own effective.before (notebooks.py:883-888, 900-925). These calls rewrite ROI/ROI_name columns inside the reader's run; the Regions cell's run, version, regions_pending and regions_seen are u
  fix: Never write another step's outputs inside a run. When a reader needs fresh regions, queue the Regions step's auto run first (as sync_regions does) and make the 
- ARCHITECTURE-09 [P1] (sample metadata propagation) Sample metadata edits reach only the main working file and only steps that list the column as an input; subsets/Measured cells keep old values, replicateBy readers are never outdated, other notebooks are never told
  ev: Code: save_samples writes samples.write_into(work["path"]) for MAIN only (notebooks.py:2342-2349); Measured cells (measured-cells.h5ad, validate.py:272-282), which becomes data_current after a Prepare that leaves cells out (notebooks.py:1236-1242), and every S
  fix: Treat sample metadata as a versioned input token (meta:<column> -> digest of that column's mapping). Write it into every data object of the notebook (or join it
- ARCHITECTURE-10 [P2] (persistence / interrupted runs) A rerun interrupted by a restart leaves a permanent "Running" version in History and no notice on the card
  ev: Observed (Xenium UMAP, seed changed 3->5, POST run, server killed after 6 s, restarted): card state "done" showing v2 (seed 3), no error, no "interrupted" note; GET .../history -> [(1,done),(2,done,current),(3,"running","Running")]. Code: _reconcile only rewri
  fix: On startup (or in _reconcile) sweep store.runs for status running/queued without a live job and mark them failed/interrupted (put_run); set cell["run"] = {inter
- ARCHITECTURE-11 [P2] (performance / single FIFO runner) Every draw, summary refresh and data probe queues behind the running analysis on the one runner thread (an uncached view switch took 19.1 s during a UMAP vs 0.8 s idle)
  ev: Code: figures/view_for/figure_file/reading/save_samples use _on_runner (notebooks.py:1624-1686, 2319, 2349); runner is one FIFO thread by design (runner.py:1-20). Observed (Xenium 247,636 cells, expX2.json): POST .../cells/<cluster>/draw {view: dotplot, opts:{
  fix: Split the queue: analysis jobs (numba parallel, must be serial) vs read-only draws that use no numba kernels (pandas/matplotlib reads of obs/uns) on a second wo
- ARCHITECTURE-12 [P2] (export / import round trip) .scimap import ignores the summaries, columns and data it carries, breaks subset data-object links, and the archive leaks absolute paths of data objects
  ev: Code: native() writes results/summaries.json, results/columns.csv and data/<file>.h5ad (export.py:344-364) but import_native reads only manifest.json and notebook.json, sets working=None and marks every run "Imported: run again" (export.py:409-432). Cell ids a
  fix: Version the archive format (v2): include runs (store.runs) and remap ids consistently (old->new map applied to cell ids, data ids, data_current, cell.data_id). 
- ARCHITECTURE-13 [P1] (reproducibility of the exported script) The exported script cannot reproduce what the notebook shows -- manual labels and sample metadata are missing, outdated/previous runs are exported as if current, UMAP defaults to randomState=None
  ev: Code: label_cells writes columns straight into the file with no run record (notebooks.py:2458-2487); export.py has no handling for label_columns or sample metadata (grep: no match), so a later step reading them fails or differs when the script runs. _done_cell
  fix: Make every data-changing action a run: manual labels as a "Label cells" pseudo-step whose run stores the bitmask (npz in the version folder) and exports as a ma
- ARCHITECTURE-14 [P2] (viewer overlay / selections) One global overlay.json and selections stored as row positions; after a re-Prepare (or another notebook's Prepare) a saved selection colours the wrong cells, and the label carries no version
  ev: Code: overlay.json is a single file under scimap root (overlay.py:43-62); a selection overlay is np.load(record["selection"]) row indices into the working file (overlay.py:133-137), re-applied on any later file by mtime key (overlay.py:96-99). Prepare can reor
  fix: Store selections by cell identity (cell_column values or the image+cell id pair) and the file generation; drop the overlay with a note when the generation chang
- ARCHITECTURE-15 [P2] (data objects) Missing data files are silently re-pointed to any same-named file; removed data objects leave their steps "done"
  ev: Code: check_data adopts the first file with the same basename in results_dir or the notebook folder "without asking" and without checking cells (notebooks.py:1339-1354); locate_data checks only the cell count although its docstring says count and names (notebo
  fix: Fingerprint every data object at creation (versions._fingerprint of obs names + n_obs, already used for kept versions) and require it on re-point. remove_data -
- ARCHITECTURE-16 [P3] (client sync) The page never sends expected_revision; edits are last-writer-wins and a slow poll response can overwrite a newer view
  ev: Code: store.mutate supports expected_revision/ConflictError (store.py:254-262) and apply_ops passes it (notebooks.py:517-521), but no static/*.js sends it (grep expected_revision: no match). flush() replaces this.view with its answer (scimapWorkspace.js:1469-1
  fix: Apply a view only if view.notebook.revision >= the one shown; send expected_revision on structural ops (remove/move/branch) and re-fetch on 409.
- ARCHITECTURE-17 [P3] (gates staleness granularity) Any gate edit in any marker of the notebook's projects outdates Cell types from gates, even for markers its rules do not use
  ev: Code: gates.revision() digests every project's whole gate store (gates.py:123-132); _gates_changed compares it with the run's effective.gates (notebooks.py:479-492), set from the same digest (tools.py:925).
  fix: Store per-(marker,image) gate digests for the markers the rules use (tools.py:903 already has `used`) and compare only those.
## beginner
- BEGINNER-01 [P1] (cell-types-from-gates (after Check quality > Leave flagged cells out)) Guided route breaks at step 4 -- "Cell types from gates" refuses to run on the quality-filtered cells, error only in a 2-second toast
  ev: Walk A steps 8-10. shots/A12-raw-error.png. Steps: tonsil_LSP1 > new notebook > Guided > Prepare > Check quality (defaults) > "Leave flagged cells out" > step 4 "Start with common cell types" > Run. Toast: "Cell types from gates rescales the raw values, and th
  fix: Make the Subset step carry .raw (and every layer) into its working file, or let gates-based typing read raw from the parent file. Until then, show the failure i
- BEGINNER-02 [P1] (name-groups (after Check quality subset, Xenium)) "Name the clusters" cannot see the clusters it just made -- "The working file has no column 'leiden_r1'"
  ev: Walk C steps 7-9. shots/C19-name-clusters.png, shots/C20-groups-options.png. Steps: Xenium > Tools > Analyze > Guided > Prepare > Check quality > Leave flagged cells out > By clustering > Normalize > PCA & neighbours > Clustering (leiden_r1, Completed on "Pass
  fix: Name groups must read the same working file (the Subset's) as the step that produced the column -- inherit the data scope of the grouping step automatically. Ad
- BEGINNER-03 [P1] (data scope / Subset step) The only escape from BEGINNER-01 silently puts the 3,016 flagged cells back into every later result
  ev: Walk A step 11. shots/A14-celltypes-allcells.png, A19-composition-table.png, A21-distance-result.png. After switching step 04 to "All cells", steps 05-08 all ran on "All cells · 60,000 cells" while step 03 Subset still shows "Completed · spatialOutlier: keep" 
  fix: When a step's data differs from the notebook's latest filter, show a yellow note on the step ("Includes 3,016 cells you chose to leave out in step 02") and in t
- BEGINNER-04 [P1] (guided analysis (RNA, "By clustering")) Guide declares itself "Complete" after 2 of 9 steps and abandons the user to the expert tool list
  ev: Walk C steps 5-6. shots/C09-clustering-chosen.png, C10-guided-expanded.png, C12-click-name-types.png. Choosing "By clustering" on the Xenium data immediately shows "Guided analysis ✓ Complete"; the rail becomes the full tool list ("PCA & neighbours · Requires 
  fix: Make Normalize and PCA & neighbours explicit guided steps for RNA data (each with what/why card), keep the guided rail as long as any required step is not done,
- BEGINNER-05 [P1] (notebook landing / project switching) Once a project has been opened there is no way, from the analysis page, to open a dataset or another project
  ev: Walk B step 1. shots/B05-project-button.png, B01-file-menu.png, B09-cohort-analyze.png. /plugins/scimap/notebook reopens tonsil_LSP1; the "tonsil_LSP1 Project" chip does nothing on click; File menu has no Open dataset; home > All projects > Analyze and home > 
  fix: Make the top-bar project chip a switcher listing projects and datasets plus "Open project / Open dataset / Create dataset" (the landing card's buttons). Make th
- BEGINNER-06 [P0] (clustering / PCA (Xenium, spatial transcriptomics)) Negative-control probes are used as genes in clustering and shown as cluster markers
  ev: Walk C step 7. shots/C17-cluster-heatmap.png and page text of step 06: "Leiden · Resolution 1 · 541 of 541 markers"; heatmap gene labels include "NegControlProbe_00034", "NegControlProbe_00002", "NegControlProbe_00013", "NegControlProbe_00022", "NegControlProb
  fix: In Prepare for Xenium/CosMx/MERSCOPE runs, move control probes/codewords (NegControl*, BLANK*, Unassigned*, DeprecatedCodeword*) out of the feature matrix into 
- BEGINNER-07 [P2] (clustering marker selection) Real gene DNAAF1 is dropped by the DNA-stain filter, and settings and result disagree on the gene count
  ev: Walk C step 7, step 06 card text: "Genes 540 of 541 · DNAAF1 left out"; after Run the summary says "541 of 541 markers".
  fix: Apply the DNA/AF/background exclusion only to imaging channels (exact names like DNA1, DAPI, Hoechst, AF*), never to RNA gene symbols; make the result line repo
- BEGINNER-08 [P1] (spatial radius units (Xenium)) Radius shown as "4.1 µm" yet each cell gets ~13 neighbours -- the µm label looks wrong
  ev: Walk C steps 3 and 10. Check quality and Cell–cell interaction show "Radius 19.3 px · 4.1 µm at 0.21 µm/px". Interaction result: "3,180,686 pairs in 1 image" for 237,470 cells (≈13.4 neighbours per cell). Cells are ~10 µm across, so 13 neighbours within 4.1 µm
  fix: Detect when coordinates are already in µm (Xenium cells.parquet) and label the radius in µm only; show "≈ N neighbours per cell" next to the radius so a wrong s
- BEGINNER-09 [P1] (spatial-distance result) Distance heatmap has no unit, no summary, and invites "everyone avoids T cells" when rare types are just rare
  ev: Walk A step 15. shots/A21-distance-result.png. Colour bar "distance" 20..80 with no unit; subtitle "10 x 10; median per image, then averaged over images"; no result sentence. The "T cells" (711 cells, 1.2%) and "Unknown" columns are uniformly far. The step car
  fix: Add the unit (µm) to the scale, a one-line plain reading ("closest pairs: … ; farthest: …"), and a caveat when a target type is <5% of cells ("rare types are fa
- BEGINNER-10 [P2] (cell-cell-interaction result) "Neighbors against chance" never says in words what red/blue mean or which pairs matter
  ev: Walk A step 16 (shots/A23-interaction-result.png), walk C step 10 (C21-interaction.png). Text: "spatialCooccurrence", "1000 permutations · Seed 0", "Pairs are not independent samples, so with this many nearly any difference has a small p", scale "co-occurrence
  fix: Add a legend sentence ("red: found next to each other more often than if cells were placed at random; blue: less often"), a top-3 pairs line, rename axes to "Ce
- BEGINNER-11 [P2] (guided progress rail) Progress counter and step states are wrong in walk A
  ev: shots/A06-after-prepare.png: "6 of 8 required steps done · 2 optional" right after step 1, and "Name the cell types · Done" before any naming (choice pre-made "From marker gates"; the beginner never got the choice that walk C offered, C08-choose-how.png). Late
  fix: Count only steps whose results exist in this notebook; show the "Choose how" decision as an open step even if gates exist.
- BEGINNER-12 [P2] (guided step cards) The next step's popup covers the result the moment it appears
  ev: shots/A08b-qc-map.png (step 4 card over the flagged-cells map the step-2 card said to look at), A18-composition-result.png, and after steps 8 and 9. Each needed a close click before reading.
  fix: Show the next-step card as an inline banner under the result (or after the user scrolls past it), not a modal over the plot.
- BEGINNER-13 [P2] (guided analysis end) No ending -- after step 10 the guide collapses to "Complete" with no summary of findings or next questions
  ev: Walk A step 18, shots/A25-nbhd-map.png. Rail becomes the expert tool list; nothing summarises what was found or how to save/share.
  fix: Final card: 4-6 plain sentences built from the run results (most common types, main regions, strongest neighbour pairs, each tagged "computed" vs "for you to ch
- BEGINNER-14 [P2] (compare groups (custom mode, dataset)) Comparing conditions is honestly blocked, but the page gives no next step and hides the descriptive view
  ev: Walk B steps 4-7. shots/B16-search.png ("No tool matches “difference between conditions”"; "condition" and "difference" also no match), B17-compare-groups.png ("Needs 3 samples per group (condition: hyperplasia 1, reactive 2)"), B23-by-condition.png (grouping 
  fix: When Compare groups is blocked, offer "See each sample side by side, grouped by condition (description only)" which adds Cell composition with Group by = condit
- BEGINNER-15 [P2] (guide picker > "Compare groups of samples") The "Compare groups of samples" guide plays a composition tour starting at "2 of 6" with an off-screen target
  ev: Walk B step 8. shots/B25-compare-guide.png. Tour title "The composition of each sample", "2 of 6", target "Off screen"; ends at "What next: The spatial steps ask where these kinds sit relative to each other." Never reaches comparing groups or the sample-count 
  fix: Start that guide at its own first step; when the comparison is blocked, its first card should explain why and offer the descriptive route.
- BEGINNER-16 [P2] (project open / notebook entry) Opening a project drops a beginner into an existing expert notebook with no visible "start guided analysis"
  ev: Walk A step 2. shots/A02-open-project.png: "Immune landscape" with "leiden_r0p6", "Leiden · Resolution 0.6 · 13 of 14 markers · Seed 0", half-done step 05. The only way out is the notebook dropdown (opens on second click, A03b-notebook-menu.png) > New notebook
  fix: On project open, if the user did not create the open notebook, show a small banner "Start your own analysis: [Guided] [Custom]"; make the notebook dropdown open
- BEGINNER-17 [P3] (notebook menu) New notebooks are named "Analysis" without asking; two identical "Analysis 8 steps" entries appear
  ev: shots/B11-nb-menu.png (Notebooks for tonsil_LSP1: "Analysis 8 steps", "Analysis 8 steps", "Immune landscape 6 steps").
  fix: Ask for (or derive) a name from the question on creation; de-duplicate or number same-name notebooks; show created date.
- BEGINNER-18 [P2] (prepare data summary) Prepare summary speaks code ("AnnData", "log1p", "reads log; originals stay in raw", "Image ID One image" for 3 images)
  ev: shots/A05-guided-chosen.png, B13-new-nb.png (dataset with 3 images still shows "Image ID One image"); Xenium: "Counts kept as they are", "The analysis reads X".
  fix: Plain labels with the term in a tooltip: "Values are log-scaled (log1p)", "Nuclear stain and background channels are not used as markers", "Your original values
- BEGINNER-19 [P2] (neighborhood detection result) Neighborhoods come out as "domain_0…domain_5", four look identical, no help naming them or choosing how many
  ev: Walk A step 17. shots/A24-neighborhoods.png, A25-nbhd-map.png.
  fix: Auto-describe each neighborhood by its top 2-3 types ("B-cell rich", "epithelial zone"), offer a Name step, and flag neighborhoods whose composition is nearly t
- BEGINNER-20 [P2] (find markers result) Markers step says "Experimental unit: cell · 237,470 replicates", contradicting the image-as-unit message everywhere else
  ev: Walk C step 8, shots/C18-markers.png.
  fix: Say "Describes clusters within 1 image; cells are not independent replicates, so scores rank genes, they do not test them."
- BEGINNER-21 [P2] (plots) Several default plots are unreadable for a beginner
  ev: C17-cluster-heatmap.png (21 x 541 genes, hairlines); C12-click-name-types.png (Normalize result: one bar at 0 for "A2M", caption "drag the line to move the gate"); A08b-qc-map.png (one stacked bar, 95% one colour, small categories invisible); PCA plot "PC1: 8.
  fix: Heatmap: default to top 5 marker genes per cluster. Normalize: show before/after total counts per cell instead of a gate histogram. QC: horizontal bar of flagge
- BEGINNER-22 [P2] (cell types from gates) "Using your gates" / "Gates from Plexora" -- the beginner never made gates and cannot see which exist or how good they are
  ev: Walk A step 9 and walk B step 6 (A10-common-types.png, B19-celltypes-cohort.png). No per-marker gate status in the rule table.
  fix: Show, per marker in the rule table, whether a gate exists, its threshold and who set it, with a "check this gate" link to the viewer.
- BEGINNER-23 [P3] (notebook header / prepare card) Long internal file paths are shown prominently
  ev: A02-open-project.png ("results in /private/tmp/claude-503/…/demo/tables", File path shown twice in Prepare data).
  fix: Show the file name only; full path on hover / in Data settings.
## biologist
- BIOLOGIST-01 [P0] (prepare / st-cell) Xenium negative-control probes are analysed as genes: they rank as cluster markers and come out 'spatially variable'
  ev: W var: 61 of 541 features are NegControlProbe_* / NegControlCodeword_* (anndata var_names). Prepare kept all 541 as markers (drive.py prepare record n_markers 541; S/working.py:181-197 non_marker_channels only uses suspectChannels' imaging patterns). Normalize
  fix: In Prepare, leave out features matching NegControl*, BLANK*, Unassigned*, Deprecated*, Intergenic*, antisense* from the marker list for every ST mode (the same 
- BIOLOGIST-02 [P0] (spatial units / st-cell) Xenium coordinates are micrometres but the page calls them pixels, so the radius shown is 4.7x too small
  ev: W obs X_centroid 22.5-9,477.7, Y 230-5,762; median nearest-neighbour distance 6.8 units; median cell_area 73 (um^2) -> the coordinates are um. GET /notebooks/nb_06c2c2f0dca7: working.coordinate_unit 'px', pixel_size 0.2125. Chips of interaction and neighborhoo
  fix: Record the coordinate unit of the working file at Prepare from what was actually read (ST readers give um), cross-check it against cell size (median NN distance
- BIOLOGIST-03 [P0] (compare) Compare groups says '0 of N cell types differ' when the design cannot reach p < 0.05 at all
  ev: S/results.py:424-426 headline '{hits} of {n} cell types differ ... at an adjusted p below 0.05'. With 3 vs 3 images the exact rank test cannot go below p = 0.1 (2/20); audit/tools/explore-compare.yaml:179 observed the smallest p 0.2 on a 3 vs 3 run and run.war
  fix: Before the headline, compute the smallest p the design can give (tl.cohortDesign or the exact permutation count). If it is above 0.05 say: 'With 3 samples per g
- BIOLOGIST-04 [P1] (results headlines (svg, region_enrichment, markers)) Headlines count p < 0.05 with cells as the unit, so 'patterned' and 'over-represented' mean nothing at this n
  ev: Xenium SVG headline (page text): '476 of 541 gene-sample pairs patterned at an adjusted p below 0.05'; a negative-control probe with Moran's I 0.027 has padj 2e-98 (W uns spatiallyVariableFeatures); spatiallyVariableFeatures_params unitOfReplication 'cell', nR
  fix: Headline by effect size, with p as a secondary filter: SVG 'N genes with Moran's I above 0.1 (clearly patterned); top: ...'; region enrichment 'Most over-repres
- BIOLOGIST-05 [P1] (unit line) The unit line calls 247,636 cells of one image '247,636 replicates'
  ev: Page text for Find markers and SVG on Xenium: 'Experimental unit: cell . 247,636 replicates.' S/results.py:146. The edge case has a good caution (S/results.py:138-145); the cell case has none.
  fix: For unit 'cell': 'Unit: cell . 247,636 cells in 1 image. Cells of one image are not independent replicates: this describes the image; to generalise, compare ima
- BIOLOGIST-06 [P1] (interaction naming) 'Cell-cell interaction' names an adjacency test as biology; the guide says neighbours 'may work together'
  ev: S/tools.py:166 name 'Cell-cell interaction'; G/modules/interaction.yaml:9-10 intro 'Kinds that touch more than expected may work together'. The step counts neighbours against shuffled labels (sp.spatialCooccurrence). The product goal forbids equating proximity
  fix: Rename to 'Neighbor enrichment' (or 'Who sits next to whom'); intro: 'Kinds found next to each other more than chance share space. That can come from signalling
- BIOLOGIST-07 [P1] (interaction result) Rare kinds and the label-shuffle null make nearly every pair 'significant'; 24-cell clusters drawn at full strength
  ev: Xenium c_a5d1e73d: 387 of 429 pairs padj < 0.05. Clusters 18/19/20 hold 24-28 cells (c_79cf42fa) yet score +1.0 with cluster 8 and padj 0 / 8e-168 (observed 150 vs expected 8.9 pairs). Imaging: 81/81 pairs significant on LSP1 (audit spatial.yaml:195). Matrix h
  fix: (1) Grey out rows/columns for kinds under a minimum (e.g. 50 cells or 0.5% of the image) with 'too few cells'. (2) Put n beside each label. (3) Offer log2 obser
- BIOLOGIST-08 [P1] (compare) Only cell-type shares can be compared between conditions; spatial results cannot
  ev: S/tools.py:933 compare kwargs what='proportion' fixed. Distance and interaction already store a per-image table (uns *_samples, audit spatial.yaml:105, :185) and tl.compareGroups accepts what='result' (P/tl/compareGroups.py: 'compositions, scores and stored re
  fix: Compare groups gets a 'What' picker: Cell-type shares | A spatial step (pick a distance or interaction step and a pair) | A marker within a cell type. Each uses
- BIOLOGIST-09 [P1] (missing analysis) No functional state within a cell type (Ki67+ tumour, PD-1+ CD8, GZMB+ CD8)
  ev: Tools list (S/tools.py:74-303): celltypes gives one label per cell; expression/markers give group means. No tool gives '% of cell type X positive for marker Y, per image'. scimappro has sc.classify and tl.gateSummary (registry, audit celltypes.yaml:160).
  fix: 'Marker positivity by group': choose a label column and gated markers; table and bars of % positive per group per image (using the gates the viewer already hold
- BIOLOGIST-10 [P1] (missing analysis) No cell density (cells per mm^2): shares only
  ev: Composition gives counts and shares (S/results.py:230-247); grep of S for density/per mm finds none. scimappro tl.populationArea exists (registry). Immune infiltration is reported as density (Immunoscore-style); a share falls when tumour cells expand even if T
  fix: Add 'Density' to Cell composition: cells/mm^2 per kind per image (and per region when Regions exists), from tissue area (QC tissue mask or alpha hull) and the p
- BIOLOGIST-11 [P1] (missing analysis) No infiltration / boundary analysis (inflamed vs excluded vs desert)
  ev: No tool measures distance of cells to a region edge or a tumour border; sp.boundaryAnalysis and sp.spatialGradients exist in scimappro (audit spatial.yaml:128, :301). Distance gives cell-to-nearest-cell only (S/tools.py:156-164).
  fix: 'Distance to a border': border = a region from the viewer or the edge of a cell type's area; output per-cell signed distance, a profile plot (density of each ki
- BIOLOGIST-12 [P1] (workflow) Nothing turns results into observations, hypotheses and next experiments
  ev: Guided routes end at compare / tissue / export / gaps (G/imaging-first-analysis.yaml:45-52, G/st-cell-first-analysis.yaml:20-29); grep 'hypothes' in G finds only markers.yaml:38. Result pages carry a headline and a unit line, not 'what this could mean / what w
  fix: A 'How to read this' drawer on each view (drafts below in reading_drafts) and a per-step 'Notes' card with three labelled lines the user can edit - Observed (pr
- BIOLOGIST-13 [P1] (neighborhoods) Neighborhoods are shown as raw shares, so near-identical domains read as distinct niches
  ev: 'What each holds' = percent stacked bars (S/views.py:488-492). LSP1: 4 of 6 domains have the global mix (audit spatial.yaml:281). Xenium c_e9bd4d69: domain_0 and domain_1 (27% and 36% of cells) differ by a few points per cluster (e.g. cluster 2 0.073 vs 0.076,
  fix: Default view: heatmap of log2(share in domain / share in image) per kind, diverging colours; mark domain pairs whose compositions correlate > 0.95 as 'near dupl
- BIOLOGIST-14 [P1] (svg) Spatially variable genes rediscovers cell-type geography and says nothing beyond it
  ev: Xenium tops: LUM, FN1, SPARC, VCAN, COL5A2 (stromal/CAF), EPCAM, DCN, IGFBP7, KRAS (page text); LSP1 tops PANCK, CD45, CD20, CD3 (audit spatial.yaml:440). These are lineage markers, patterned because cell types are. The question a biologist asks - which genes 
  fix: Add 'Within cell type' (choose a label and a group; Moran's I on that group's cells with a graph among them), and a reading line: 'genes that mark a cell type a
- BIOLOGIST-15 [P1] (quality / st-cell) Check quality on ST ignores transcript counts and control-probe fraction
  ev: Xenium c_45d65d96 headline: '10,166 of 247,636 cells flagged (4.1%): 32 crowded, 4,900 edge, 510 isolated, 4,724 size' - no count-based reason. W obs has transcript_counts, control_probe_counts, control_codeword_counts, total_counts; grep of S for these names 
  fix: For st-cell: flag cells below a transcript-count floor (e.g. < 10 or the lower 1%), with fewer than N genes, or with control fraction above ~5%; show the histog
- BIOLOGIST-16 [P2] (markers / name_groups) Clusters defined by one gene or by a few dozen cells are offered for naming without a warning
  ev: Xenium c_6f827075: cluster 0 top marker MTRNR2L11 score 422.25 (99.7% of group), next IGHG2 score 1.55; clusters 18, 19, 20 hold 24, 28, 24 cells and have empty top-marker lists.
  fix: In Find markers and Name groups mark 'driven by one gene (check it is not an artefact)' when the top score is > 10x the second, and 'under 0.1% of cells: likely
- BIOLOGIST-17 [P1] (region_expression) Expression between regions (tumour core vs margin) cannot succeed from the form
  ev: audit/tools/explore-compare.yaml:233-235: every run with region names shared across images failed ("'imageid' takes more than one value ..."); one image failed 'No comparison had at least 2 ROIs on each side'. Core-vs-margin expression is a standard question.
  fix: Build one profile per image x region (pseudobulk), test target vs reference paired by image; with one image say that only a description is possible and show the
- BIOLOGIST-18 [P1] (labels default) Spatial steps default to the latest label column, including neighborhoods (circular analysis)
  ev: S/tools.py:1135-1158 default_choice/_latest; audit spatial.yaml:23-30 observed Distance/Interaction/Cell types by region opening on 'neighborhoods'. Interaction on domains built from the same radius graph is circular.
  fix: Default to the named cell-type column, then clusters; never neighborhoods or regions; say which column in the chip.
- BIOLOGIST-19 [P2] (expression heatmap) Per-marker z-scored heatmaps make every marker look high somewhere
  ev: S/views.py:270-275 (standard scale), audit explore-compare.yaml:129 (means 3.65-3.72 shown as full range), celltypes.yaml:149.
  fix: Grey out columns whose range across groups is below a small absolute difference; show the raw mean on hover and a 'Values: z-score per marker' caption.
- BIOLOGIST-20 [P2] (missing analysis) No link to patient outcome or response, no gene-set scores for ST
  ev: scimappro cl.survivalAnalysis, cl.responseAssociation, sc.geneSetEnrichment, sc.markerScore exist (deferred tool list of the plexora MCP); no notebook tool calls them (S/tools.py:74-303).
  fix: Later: 'Associate with outcome' on per-patient features (shares, densities, spatial scores) with the cohort gate; 'Score a gene set' for ST (IFN-gamma, exhausti
- BIOLOGIST-21 [P2] (region_enrichment) Cell types by region has no figure and lumps enriched with depleted
  ev: audit spatial.yaml:362 (figures [], headline '12 of 12 ... over- or under-represented'); S/results.py:574.
  fix: Region x cell type heatmap of log2 ratio (diverging), one dot per image beside it; headline names the top enriched and top depleted pair.
- BIOLOGIST-22 [P3] (guides) 'What this notebook does not do yet' still lists regions
  ev: G/modules/gaps.yaml:13 lists 'Regions of interest: drawing or defining regions and counting or comparing the units inside them' while Regions, Cell types by region and Expression between regions are tools (S/tools.py:245-279).
  fix: Replace with what is really missing: density, positivity within a type, spatial comparison across groups, boundary distance, outcome association.
## computational
- COMPUTATIONAL-01 [P0] (interaction (sp.spatialCooccurrence) / primary view) The interaction matrix colours by neighbour abundance, not by enrichment over chance
  ev: P/sp/spatialCooccurrence.py:646-662: `score` = observed pair count / centre-type cell count, divided by the row maximum, times sign(observed - expected). Its size is how common the neighbour type is next to that centre type; only its sign comes from the null. 
  fix: Draw logRatio (log2 observed/expected, signed, symmetric colour scale) as the default matrix value and title it "Times more (or fewer) neighbours than chance"; 
- COMPUTATIONAL-02 [P0] (interaction / statistics) Every pair is "significant" because edges are the unit; the page equates p with importance
  ev: Same run: 81 of 81 pairs (100%) have pval_adj < 0.05, including pairs only 10-20% from chance (logRatio -0.14 .. -0.28). The p-value is a normal approximation of the permutation z (P/sp/spatialCooccurrence.py:642 `2*norm.sf(|z|)`), adjusted within each image o
  fix: Rank and filter by effect size (|logRatio|) with the permutation p as a secondary gate; state in the headline "N of M pairs differ from chance by more than 25%"
- COMPUTATIONAL-03 [P0] (cluster (tl.cluster) / call construction) Clustering on chosen genes silently clusters the whole PCA graph; the chip claims the subset
  ev: S/tools.py:861-874 always passes useGraph=True; P/tl/cluster.py:1194-1199 + 1458-1468: with a stored obsp['connectivities'] Leiden partitions that graph and "the matrix is not read at all", so subsetMarkers and layer are ignored. Observed on Xenium (nb_f4bc190
  fix: When markers or layer are set on Cluster, pass useGraph=False (private kNN over the chosen markers of the chosen matrix, scaled) or rebuild PCA+neighbours on th
- COMPUTATIONAL-04 [P0] (dependency tracking (notebooks._reads/_columns_made, facets)) Rewriting a layer or graph never outdates the steps that read it
  ev: S/notebooks.py:690-706: a step's reads are its obs input columns plus its colour column; what it made is its label. Layers (log, normalized, scaled, gated), obsm (X_pca, umap) and obsp (connectivities) are not in the lineage, and S/facets.py:20-31 tracks only 
  fix: Give every call a declared reads/writes set over all slots (obs:, layers:, obsm:, obsp:, uns:) - SCIMAP Pro already declares them per function (registry require
- COMPUTATIONAL-05 [P0] (coordinates / units (st-cell)) Xenium positions are micrometres but the notebook calls them pixels and converts them again
  ev: S/working.py:482-484 records readXenium coordinates as "um"; the file's X_centroid spans 22-9,478 and cell_area has median 73 um^2 (observed, xcoords.py) - micrometres. Yet the working record/data type say coordinate_unit 'px', microns_per_unit 0.2125 (GET not
  fix: Take coordinate_unit from the working file's own record (record["coordinates"]) over facts; set the radius field unit from work.coordinate_unit and convert only
- COMPUTATIONAL-06 [P1] (normalize / quality (st-cell)) No count-depth QC before normalization; 12% of Xenium cells have <20 counts and are scaled up to 10,000
  ev: Xenium total_counts: median 56, 1st percentile 4; 182 cells with 0 counts, 9,978 with <10, 30,230 (12.2%) with <20 (observed). SCIMAP Pro's own st-cell recipe starts with a qc wave (qc-metrics, qc-filter, minCounts 20 for a targeted panel; P/ai/_harness/parame
  fix: On counts data add "Too few counts / genes" to Check quality (pp.qcMetrics + pp.filterCells with the recipe's minCounts/minGenes, adaptive: max(recipe floor, 3 
- COMPUTATIONAL-07 [P1] (region_expression (sp.roiPseudobulkDE) / call construction) Pseudobulk DE sums logged values although the function needs counts; the image pairing is ignored
  ev: S/tools.py:967-970 passes matrix_for(work, takes_log=False) = layers['log'] (log1p of normalized counts on ST, log1p intensities on imaging). P/sp/roiPseudobulkDE.py:143-146: "layer ... should hold counts, which are what a pseudobulk sum means"; :300-303 sums 
  fix: ST: pass the raw counts layer (X / raw) and let the function do log-CPM (or pydeseq2). Imaging: aggregate the mean of log intensities per region x image (no CPM
- COMPUTATIONAL-08 [P1] (compare (tl.compareGroups) / statistics) Compare groups opens at 3 samples per group, where no result can reach p < 0.05; no power warning
  ev: S/tools.py:513-549 MIN_SAMPLES = 3 enables the tool at 3 per group. tl.compareGroups uses Mann-Whitney / Kruskal on per-replicate proportions (P/_stats.py:521-524) with BH over cell types (P/tl/compareGroups.py:631-636). scipy exact Mann-Whitney minimum two-si
  fix: Show before running: "With n1 and n2 samples the smallest possible p is X; after correction over K cell types nothing can pass unless ...". Lead the result with
- COMPUTATIONAL-09 [P1] (compare / region_expression / unit of replication) Replicate defaults to the image even when a patient column groups several images
  ev: S/tools.py:932 and :966: replicate = chosen column else the image column; S/tools.py:518-549 counts samples per group by image rows of the sample table, not by patient. No design check is run (SCIMAP Pro's st recipe runs tl.cohortDesign first: catalogue templa
  fix: When a sample column is constant across >1 image and nests the images (a patient/donor id), default Count each to it and say why; count MIN_SAMPLES on that unit
- COMPUTATIONAL-10 [P1] (svg (sp.spatiallyVariableFeatures) / statistics) 88% of genes are called "patterned" because cells are the unit; most have negligible Moran's I
  ev: Xenium run c_62a11750 (Moran's I, knn 6, 247,636 cells): 477 of 541 genes pval_adj < 0.05, 295 of them with I < 0.05; median I 0.026 (observed). Headline (S/results.py:445-462) counts "N of M gene-sample pairs patterned" by p. The p is the analytic normal appr
  fix: Headline by effect: "K genes with Moran's I above 0.1 (clearly patterned), M weakly"; keep p as a filter. With several images, require consistency (I > threshol
- COMPUTATIONAL-11 [P2] (cluster / umap (imaging) / matrix) Imaging clusters and UMAP run on unscaled log intensities with no PCA; markers weigh by their spread
  ev: S/tools.py:861-864 imaging: layer 'log', no scaling; PCA & neighbours is hidden on imaging (GET notebook nb_6888429eb42c availability pca hidden:true), so P/tl/cluster.py:1217-1223 (scale 'auto' off for expression) builds a kNN on the raw log matrix. LSP1 per-
  fix: Imaging default: pp.scale (z-score per marker, maxValue 10) on the log layer into 'scaled' and cluster that (the code already exists for imaging PCA, S/tools.py
- COMPUTATIONAL-12 [P2] (spatial radius (interaction, neighborhoods, quality, svg) / defaults) Imaging radius is a fixed 30 px; SCIMAP Pro's data-derived reach is used only on counts data
  ev: S/tools.py:801-807 reads recipe defaults only when _rna(work); S/modes.py:56-58 maps radius to @maxDistance. P/ai/_harness/parameters.py:56-62 derives reach = 2 x diameter from median area (or NN spacing). LSP1: median Area 130 px^2 -> diameter 12.9 px -> 25.7
  fix: Imaging default radius = 2 x sqrt(4 x median(Area)/pi) in the coordinates' units (fallback 3 x median NN spacing), shown as "about two cell widths (N px, M um)"
- COMPUTATIONAL-13 [P2] (cluster / neighborhoods / umap / randomness) Seeds are stored but stability is never measured; UMAP has no seed at all
  ev: S/tools.py:12-14, 877: UMAP randomState None by default (chip "No seed"), so the layout cannot be reproduced from the record. Leiden seed 0 vs 1 gave 9 vs 7 clusters on LSP1 (audit/tools/celltypes.yaml:213, observed by the audit). k-means neighbourhoods with n
  fix: Default UMAP seed 0. After Cluster/Neighborhoods, run 3-5 extra seeds on the fit sample and report the mean ARI to the stored labels and the cluster count range
- COMPUTATIONAL-14 [P2] (distance (sp.spatialDistance)) Distances have no null; nearest distance is mostly abundance
  ev: P/sp/spatialDistance.py docstring "There is no null model" (audit spatial.yaml:121,146); LSP1 median distance to the small cluster 4 = 1,038 px from 8 of 9 kinds, versus 20.6 px from cluster 4 to itself (audit spatial.yaml:120): rarity, not avoidance. The matr
  fix: Add an expected distance under label permutation within image (same positions) and draw log2(observed/expected median); keep the raw distance as a secondary vie
- COMPUTATIONAL-15 [P1] (cluster / name_groups / expression summaries (st-*)) On counts data the cluster heatmap and "Top markers" are means of raw counts, not normalized values
  ev: S/results.py:108-116 group_means calls pl.heatmap with no layer; P/pl/heatmap.py:26 layer=None reads X; S/views.py:221-223 and :272-273 default the heatmap/dotplot layer to "X". On Xenium X is raw counts (working layers ['X'] before Normalize). Observed: GET .
  fix: On counts data read layers['log'] (the layer the step itself used) for every summary, heatmap, dotplot and violin by default; generally default the view layer t
## interpretation
- INTERPRETATION-01 [P0] (Prepare / Name groups / Clustering (Xenium)) Xenium negative-control probes are analysed as genes and are the 'Top markers' of 17 of 21 clusters
  ev: [observed] GET cells/c_000d2a5e/result: top_markers (the 'Top markers' column of Name groups, J/scimapCells.js:676,692) lists NegControlCodeword_*/NegControlProbe_* first for 17 of 21 clusters, e.g. cluster 0 ['NegControlCodeword_0511','NegControlCodeword_0526
  fix: At Prepare for Xenium/CosMx/MERSCOPE, recognise control features by name (NegControlProbe_, NegControlCodeword_, UnassignedCodeword_, BLANK_, DeprecatedCodeword
- INTERPRETATION-02 [P1] (Name groups 'Top markers' (results.labels_summary)) 'Top markers' are ranked by z-score of group means with no effect floor, so noise tops the list
  ev: [observed+code] S/results.py:167-170 keeps the 3 markers with the highest per-marker z-score across groups (>0.5). A feature with mean 0.001 in one group and 0 elsewhere reaches the maximum z (sqrt(k-1)=4.47 for 21 groups, the Xenium heatmap zmax 4.472). That 
  fix: When a Find markers step exists for the column, show its tops (rankFeatures score, already tested). Otherwise rank by log fold change of the group mean against 
- INTERPRETATION-03 [P1] (Dot plot (page)) The dot plot's size legend shows 25%, 50% and 100% as three identical dots
  ev: [observed] Page figure JSON: the three legend traces have marker.size 4.33/4.33/4.33 (Xenium) and 6.0/6.0/6.0 (imaging); SCIMAP Pro sent 6.5/12/23 (P/pl/_interactive/_render.py:1105-1110). S/figures.py:428-436 overwrites every scalar marker size of a scatter t
  fix: In restyle skip traces whose x is [None] (legend-only) or skip the size rewrite entirely when spec fn is 'dotplot' (one line). Add a regression test on the dot 
- INTERPRETATION-04 [P1] (Dot plot (page vs export)) On the page dot diameter, not area, is proportional to the share expressing, contradicting the plot's own note
  ev: [code+observed] Page: plotly marker.size is a diameter; SCIMAP Pro sets size = fraction*22+1 (P/pl/_interactive/_render.py:1093-1094), so a 25%-expressing group draws 0.08x the area of a 100% group (6.5^2/23^2). Export: matplotlib s (area) = fraction*maxDotSiz
  fix: In SCIMAP Pro's interactive Dots use size = MAX_DOT*sqrt(fraction) (or marker.sizemode='area' with sizeref), and the legend dots the same way, so page and PDF a
- INTERPRETATION-05 [P1] (Export (dot plot, heatmap, correlation)) Exported dot plot of a many-feature dataset has invisible dots; the page's point size never reaches the export
  ev: [observed] Default Xenium dot plot exports 541 genes x 21 groups at 7.2x4.7 in (PNG 2160x1421 at 300 dpi): every dot is a speck and only every ~10th gene is labelled (exports/xenium/expression_c_50b75744_dotplot.png). Cause chain: views._dotplot defaults marke
  fix: (1) Default markers for >30 features: the markers step's tops (5 per group, deduplicated) or the 30 most variable; (2) pass maxDotSize = auto * points^2 to the 
- INTERPRETATION-06 [P1] (Dot plot ordering) Dot plot orders groups as text (0,1,10,...,19,2,20,3) and the export flips it upside down
  ev: [observed] Page y ticks ['0','1','10','11',...,'19','2','20','3',...,'9'] with range [20.6,-0.6] (0 at top); the export puts 0 at the bottom (dot12_p1.0.png). Cause: groups = sorted(pd.unique(labels)) on strings (P/pl/dotplot.py:297-298); page reverses the axi
  fix: Use the column's categorical order with natural sort (results.natural already exists, S/results.py:57) and the same top-to-bottom orientation in both renderers;
- INTERPRETATION-07 [P1] (Dot plot on imaging data) On imaging the dot plot's size channel is constant (every dot 100%), yet it is a default panel
  ev: [observed] imaging expression dotplot page sizes min=median=max=23 px (all fractions 1.0, intensities never 0); screenshot imgdot-c_698fad62.png: a grid of equal discs. DEFAULTS expression = (heatmap, dotplot) (S/views.py:597); dotplot also offered for cluster
  fix: On imaging, default the second panel to Violin; offer the dot plot only on a gated/rescaled layer where SCIMAP Pro's 'fraction > 0' becomes 'fraction above the 
- INTERPRETATION-08 [P1] (Heatmap labels) Heatmap colour bar says 'Mean expression in group' over z-scores; y axis says 'Categories'; hover says 'value'
  ev: [observed] Page JSON imaging cluster heatmap: z range -1.56..2.45, zmid 0, colorbar 'Mean expression in group', y title 'Categories', hover 'value: %{customdata[0]}'; export SVG text identical ('Mean expression in group', 'Categories'). Source: P/pl/heatmap.py
  fix: colorbarLabel = 'z-score of the group mean (each marker)' when standardScale is 'column' ('each group' for 'row'); ylabel = groupBy; hover shows the raw mean, t
- INTERPRETATION-09 [P1] (Expression views on Xenium) Xenium raw counts are taken for log values, so every expression view reads raw, unnormalised counts
  ev: [observed] Working record x_logged True while its own checks say X integer True, looks_logged False, max 58. Heuristic S/working.py:674-682 ('max <= 30 means logged', tuned for 16-bit intensities) misreads sparse counts. views.context then sets log False (S/vi
  fix: Decide x_logged from checks.matrices.X (integer and not looks_logged means counts); for st-* modes default every expression view's layer to the Normalize layer 
- INTERPRETATION-10 [P1] (Units of distance and radius (Xenium)) Xenium centroids are recorded as microns but every chip and radius field says px
  ev: [observed] Working record coordinates 'um' (S/working.py:482-484, 'readXenium writes centroids in microns'); data type coordinate_unit 'px', microns_per_unit 0.2125 (S/facts.py:29-31, 79). Chips: 'Radius 19.3 px' on interaction and neighborhoods (S/tools.py:11
  fix: For a readXenium table set coordinate_unit 'um' and microns_per_unit 1 in facts.tenx_context; print the unit on every distance colour bar, hover and CSV header 
- INTERPRETATION-11 [P1] (Spatially variable genes headline) SVG headline counts any adjusted p < 0.05 as 'patterned' at 247,636 cells, including I = 0.003 and control probes
  ev: [observed] Headline '476 of 541 gene–sample pairs patterned at an adjusted p below 0.05, by Moran's I' (S/results.py:451-458). In the table CDH16 I=0.0027 (adj p 0.042), CSF3 I=0.0031 count as patterned; 5 negative-control probes are 'patterned' (I up to 0.027
  fix: Headline on effect: 'Strongest spatial pattern: LUM (I 0.6), FN1, ... 38 genes with I >= 0.1, 120 between 0.02 and 0.1. With 247,636 cells nearly every gene has
- INTERPRETATION-12 [P1] (Compare groups headline) 'N of M cell types differ' equates an adjusted p below 0.05 with a difference and absence with sameness
  ev: [code] S/results.py:424-426: strong '{hits} of {n} cell types differ', rest '... at an adjusted p below 0.05, with each of {n} samples counted once'. With 3 samples per arm (the minimum, S/tools availability) only very large effects can pass; '0 of 8 cell type
  fix: '2 of 8 cell types have an adjusted p below 0.05 (B cells: +12 points, 95% CI 4 to 20). The others are not shown to differ: with 3 samples per group only large 
- INTERPRETATION-13 [P2] (Experimental-unit line) Cells are called 'replicates' ('Experimental unit: cell · 247,636 replicates')
  ev: [observed] markers and svg results unit text 'Experimental unit: cell · 247,636 replicates' (S/results.py:146); only neighbour pairs get the 'not independent' caution (S/results.py:138-145).
  fix: For unit cell: 'Each cell counted separately: 247,636 cells from 1 sample. The p-values rank features in this sample; they do not generalise to other samples.' 
- INTERPRETATION-14 [P2] (Chips) Gene expression chip says 'Per image' although the means are pooled over all cells
  ev: [observed] chips ['By leiden_r1', 'Per image'] on expression c_50b75744 and c_698fad62; S/tools.py:1233-1234 writes 'Per image' for composition and expression alike, but group_means/heatmap/dotplot pool every cell (no per-image split; calls observed).
  fix: Expression: 'Pooled over 3 images' (or 'One image'); composition: 'Share per image'.
- INTERPRETATION-15 [P2] (Histogram / two-marker views) Histogram and two-marker views say 'drag the line to move the gate' where there is no gate
  ev: [observed] notes on normalize/expression/quality histograms: '247,636 cells, 1 image(s); drag the line to move the gate'; 'two': 'drag a line to move its gate'. S/figures.py:156 copies SCIMAP Pro's subtitle; restyle removes the controls.
  fix: Strip the gate clause in figures._subtitle unless the view belongs to the Gate step.
- INTERPRETATION-16 [P2] (Export (tissue map, PCA)) Exported tissue maps and PCA are a 40,000-cell sample, and neither page nor file says so
  ev: [observed] Xenium cluster tissue SVG holds 40,021 <use> markers for 247,636 cells; imaging LSP1 40,007; PCA 40,022. views._scatter passes maxPoints=TISSUE_POINTS (S/views.py:27, 211-212) and the graph view maxPoints too (S/views.py:566); export reuses the spec
  fix: Export with maxPoints None and rasterised points (SCIMAP Pro keepVectorIfAsked); page subtitle '40,000 of 247,636 cells shown, sampled within each group'.
- INTERPRETATION-17 [P2] (Default features of views) Violins and histograms open on the first genes of the alphabet (A2M, ACE2, ACTA2, ...)
  ev: [observed] calls: sm.pl.violin(keys=['A2M','ACE2','ACTA2']), distPlot(markers=['A2M','ACE2','ACTA2','ACTB','ADAM28','ADH1C']); S/views.py:247, 441, 514, 559-562 take markers[:3] / [:6].
  fix: Default to the markers step's top genes for the chosen groups, else the most variable; say which in the subtitle.
- INTERPRETATION-18 [P2] (Cell composition 'Grouped by a sample column') 'Grouped by a sample column' defaults to a QC flag column
  ev: [observed] imaging composition grouped view title 'Share of cells, grouped by spatialOutlier_size'. Ctx.splits takes any category column with 2..n_images values (S/views.py:119-122); the flag columns written by Check quality qualify.
  fix: Splits = sample-metadata columns only (role sample/condition from Prepare); hide the view when there are none.
- INTERPRETATION-19 [P2] (Cell composition 'Sample similarity') Sample similarity shows three images as identical (Pearson 0.9995-1.0 on a -1..1 scale)
  ev: [observed] composition similarity page z range 0.99951..1.0, colour scale -1..1 diverging: a solid dark-red 3x3. Pearson across cell-type shares is driven by the largest types; any two tissues of one kind score ~1.
  fix: Use a compositional distance (Aitchison on CLR shares, or Bray-Curtis), colour over the observed range, print values, and say 'how different the mixes are; with
- INTERPRETATION-20 [P2] (Dot plot colour) Dot plot uses the diverging RdBu map for an unsigned 0-1 scaled mean; 'Color scale: Marker' means different things on two plots
  ev: [observed] page colorscale #053061..#f7f6f6..#67001f with cmin 0 cmax 1 (white = 0.5); export identical. P/pl/dotplot.py:265 asks continuousMap(HEATMAP, 'sequential') but HEATMAP is RdBu. Low values are pale blue on white, read as 'down'. The heatmap's 'Marker
  fix: Sequential map (viridis or Reds) for the dot plot; label the control 'Scaled 0-1 per marker' vs 'z-score per marker'.
- INTERPRETATION-21 [P2] (Heatmap vs dot plot marker sets) Side-by-side heatmap and dot plot show different markers (DNA1 only in the heatmap) in different orders
  ev: [observed] imaging expression: heatmap '5 group(s) x 14 marker(s)' with DNA1, dot plot '13 marker(s)'; screenshot imgdot-c_698fad62.png. Ctx.markers drops nuclear channels (S/views.py:108) but _heatmap passes subsetMarkers None (S/views.py:231-235).
  fix: Heatmap subsetMarkers defaults to c.markers; dot plot follows the heatmap's column order.
- INTERPRETATION-22 [P2] (Clustering / Check quality on ST) Near-empty Xenium clusters (24-250 cells, no marker expressed) are presented as groups with no warning
  ev: [observed] cluster sizes 17: 250, 18: 24, 19: 28, 20: 24; their dots are empty in every narrowed dot plot (dot12_p1.0.png) and top_markers is [] for 18-20. Check quality on Xenium flagged size/edge/isolated/crowded only (headline: '32 crowded, 4,900 edge, 510 
  fix: ST Check quality adds total counts, features detected and control share (flag below the 1st percentile / above 5% controls); the cluster headline names groups u
- INTERPRETATION-23 [P0] (Spatial distance (cross-step contamination, seen on the views)) First Spatial distance step now draws a 7 x 5 matrix mixing cell types with another step's neighborhoods
  ev: [observed] nb_71f0ffbb318d c_ca3a41dd (From leiden_r0p6_annotated): matrix rows 5,6,B cells,...,Macrophages and columns domain_0..domain_4 (from c_91ad14c7, From neighborhoods); its tissue view fails "'spatialDistance:5' is not a column in obs"; export identic
  fix: As X1: unique default label per step (spatialDistance_2), and a stale mark when a step's uns key was rewritten.
- INTERPRETATION-24 [P3] (Axis labels (page and export)) Marker labels collide on the dot plot (page and export)
  ev: [observed] export 'EPCAMPECAM1ACTA2' run together (dot12_p1.0.png); page imaging x axis 'CD8CD20CD45CD68CD163FOXP3...' (imgdot-c_698fad62.png): SCIMAP Pro sets tickvals/ticktext so restyle's tickangle 'auto' (S/figures.py:291-292) is not reached for scatter-ba
  fix: Treat a dot plot's ticktext axis as categorical in restyle (tickangle auto); in matplotlib rotate when label width > pitch.
## owner
- OWNER-01 [P1] (figure export (all views; seen on expression dotplot, Xenium)) Exported plots do not look like the displayed plot; Xenium dotplot export has tiny dots
  ev: Owner report (2026-11-29). Lead, read from code, not yet reproduced: figures.export (server/figures.py:249-275) calls the SCIMAP Pro pl.* function in matplotlib with the page's spec and only dpi=300 (figures.py:269). No figsize, font size or marker cap is pass
  fix: Export what the page shows: the same markers/groups/order/narrowing, and a figure size derived from the displayed panel's aspect and item counts (or a chosen jo
- OWNER-02 [P1] (guided analysis (auto-advance)) In guided mode the next step opens by itself when a step finishes, leaving no time to look at the result
  ev: Owner report (2026-11-29). Independently observed by the UX reviewer as UX-04: after Check quality ran, within 6 s the result was dimmed under the next step's intro modal (r1/ux/shots/10-quality-done-1440.png). Code: ScimapWorkflow.advance (static/scimapWorkfl
  fix: When a step finishes, stay on its result. Under the result, a Next block names the next step with its one-line why. The next step, and its intro shown once, ope
- OWNER-03 [P1] (guided analysis (step intro popup)) The guided step popup feels unintentional; users should anticipate it, and it should look designed
  ev: Owner report (2026-11-29). Related: OWNER-02 and UX-04. The intro (static/scimapIntro.js, built on ws.dialog with the .sm-intro-part / .sm-intro-glyph / .sm-intro-kicker layout) opens over the page when advance() fires, not as the answer to something the user 
  fix: Make the explanation the visible result of the user's own action, and design it as part of the product: 1. Announced before it appears. The Next block under a r
- OWNER-04 [P1] (Find markers, Top markers view (and every view with a quick control)) Markers per cluster plot shows only cluster 0
  ev: Owner report (2026-11-29). Cause, read from code, not yet reproduced in the browser: SCIMAP Pro pl.rankFeatures draws one group at a time, so the view takes groups=[_pick_group(c, o)] and declares the group as a quick control (server/views.py:519-529, quick=("
  fix: For Top markers, show every group at once as the primary view: small multiples, one bar list per cluster in a grid, or a cluster x top-marker dot plot. Keep one
- OWNER-05 [P1] (right sidebar view cards and the step's plot area) Choosing a plot in the right sidebar should replace what the step shows; instead there are empty plots and unintended stacking or misalignment
  ev: Owner report (2026-11-29). Read from code, not yet reproduced: a card click calls ScimapViews.setView(cell, current panel, view) (static/scimapInspector.js:238), so only the panel the inspector follows changes. 7 of 14 view families open with two panels (serve
  fix: One plot per step by default (plan 4.6, views.primary). A sidebar card replaces that plot in place, keeping the frame's height while the new one draws, with a l
- OWNER-06 [P2] (heatmaps (spatial transcriptomics above all; every categorical heatmap)) The white grid between heatmap cells hides the heatmap when there are many features
  ev: Owner report (2026-11-29). Cause, from code: server/figures.py:447-449 sets xgap = ygap = 1 px on every heatmap with a categorical axis, whatever the number of cells. With hundreds of genes a column is 2-3 px wide, so the white gaps cover about a third or more
  fix: Draw gaps only when a cell is large enough to read them as a table: for example at least 14 px in both directions, or 30 columns or fewer. Otherwise no gaps. Wh
- OWNER-REQ-01 [REQ] None
- OWNER-REQ-02 [REQ] None
- OWNER-REQ-03 [REQ] None
- OWNER-REQ-04 [REQ] None
- OWNER-REQ-05 [REQ] None
## power-user
- POWER-USER-01 [P1] (export (script) / PCA & neighbours) Exported script crashes on a PCA & neighbours step and drops the neighbour count
  ev: Exported PU cohort (format=py) line 39: sm.pp.neighbors(adata, layer='scaled', nComps=12, useHighlyVariable=False, randomState=0, recompute=True). Running it with the plexora python: TypeError: neighbors() got an unexpected keyword argument 'nComps' (run_cohor
  fix: Build the export's pp.neighbors line from the same kwargs the run used (nNeighbors=30, no nComps/layer unless the function takes them); add a test that execs ev
- POWER-USER-02 [P1] (reproducibility (notebook vs exported script)) Same parameters and seed give a different clustering (ARI 0.78) in the exported script because of float32 vs float64
  ev: tl.cluster(layer='raw', log=True, 7 markers, randomState=0): notebook file ARI 1.0 over 3 recomputes; script output vs notebook ARI 0.7842, sizes [11765,9616,...] vs [11733,9452,...]. Cause: notebook h5ad stores X/raw/log as float32, script's readIntensityTabl
  fix: Make Prepare and the script use one dtype (cast to float32 in the script, or keep float64 in the saved file) and record dtype in Run details; ideally have the n
- POWER-USER-03 [P2] (UMAP) UMAP defaults to no seed, so the layout changes on every run and cannot be reproduced from the record
  ev: UMAP card: 'No seed'; run warning 'No seed: the layout changes each run. Add a seed to keep it the same.' effective.kwargs has no randomState (nb_1ab463545877 step 07). Clustering and interaction default to seed 0.
  fix: Default the UMAP seed to 0 like the other steps (still editable, 'None' selectable) so a stored plot is reproducible; a warning is not enough.
- POWER-USER-04 [P2] (UMAP lasso labelling / export) A lasso label is not a notebook step, so it is missing from history and from the exported script
  ev: After labelling 8,330 cells ('Already labeled 8,330' in column cell_label), cells list of nb_1ab463545877 is unchanged (last step is UMAP) and the exported .py/.ipynb has no cell_label/selection code. Screenshot shots/28-annotate.png.
  fix: Record each Label action as a step (or a group of the step) storing the selection (cell ids or the polygon in embedding coordinates) and export it as sm.tl.labe
- POWER-USER-05 [P2] (UMAP -> Tissue map) The lasso selection disappears when the view is switched to Tissue map
  ev: Lasso 8,330 cells on Embedding; click 'Tissue map': no highlight and no selection chip (shots/31-tissue.png, legend covers part of the tissue). To see them in tissue one must label then Color by cell_label, or Open in viewer.
  fix: Carry the active selection into Tissue map as highlight/dim (the Embedding view already has Highlight/Dim/Only) and add 'Show in tissue' under the selection chi
- POWER-USER-06 [P2] (History / compare) Compare works only between versions of one step; two clusterings in two steps cannot be compared
  ev: History compare (shots/12-compare.png) shows settings diff + ARI 0.87 for v1 (res 1) vs v2 (res 0.5) of the same step. Steps 03 (leiden_r2) and 04 have no way to be compared to step 02. Also no side-by-side plots; v2 overwrote nothing (labels leiden_r1 vs leid
  fix: 'Compare with...' choosing any two label columns: side-by-side tissue/UMAP, confusion matrix, ARI/NMI, with the step of origin named.
- POWER-USER-07 [P2] (Cell composition / Compare groups) Compare groups is blocked in the sidebar with a reason but the server accepts it and then fails with a mislabelled error; no descriptive fallback is offered
  ev: Sidebar: 'Needs 3 samples per group (condition: hyperplasia 1, reactive 2)'. API PATCH add_cell tool=compare succeeds; run fails: code invalid_input, title 'That setting cannot be used', message '... fewer than 3 replicates of imageid: {P01: 1, P02: 1, P03: 1}
  fix: Refuse add_cell server-side with the same reason; default groupBy to the first sample column with >=2 levels (condition); title 'The data is too small for this 
- POWER-USER-08 [P2] (Clustering / Run details) The neighbour graph used by Leiden is not shown or stored anywhere
  ev: tl.cluster signature has leidenNearestNeighbors=None; the card says 'Leiden · Resolution 1 · 13 of 13 markers · Seed 0 · Fit on a sample of large tables · Matrix log' with no k. h5ad obsp is empty after clustering, uns['leiden_r2_params']['graph']='' , no neig
  fix: State on the card and in Run details which graph was used ('built here, k=15' / 'from step 04, k=30') and the effective k; show defaults in the Advanced list.
- POWER-USER-09 [P3] (Clustering card text) Card says 'Fit on a sample of large tables' for tables far below the 200,000-cell threshold
  ev: 60,000-cell run: card text 'Fit on a sample of large tables'; uns params fitSample 60000, sampleMethod 'none', fitted 60000 (all cells).
  fix: Show the resolved value ('Fit on all 60,000 cells').
- POWER-USER-10 [P2] (History 'Call' for PCA & neighbours) The recorded call for PCA & neighbours omits the pp.scale and pp.pca calls that ran before it
  ev: History version call: 'sm.pp.neighbors(adata, nNeighbors=30, randomState=0, recompute=True)'. effective.before holds pp.scale (maxValue 10) and pp.pca(nComps=12, useHighlyVariable=False); the user's 'components 12' is nowhere in the shown call.
  fix: Show the full sequence in the Call row, as the exported script does.
- POWER-USER-11 [P2] (Export (cohort)) Exported cohort script drops the sample metadata (patient, condition, timepoint)
  ev: Notebook obs columns: patient, condition, timepoint (from Sample details). Script results.h5ad obs: DNA1, X_centroid, Y_centroid, Area, CellID, imageid, batch, leiden_r0p6 only; no tl.addMetadata call in run_cohort/PU_cohort.py.
  fix: Emit sm.tl.addMetadata(... ) for the notebook's sample table (or write it to a CSV in the bundle and read it).
- POWER-USER-12 [P3] (Run details) Run details hides anndata/numba versions and the seed/dtype/graph that are in the stored record
  ev: Stored run.software has scimappro, plexora, anndata, numba, python; Run details panel shows only Scimap Pro, Plexora, Python (shots/35-run-details.png). The export markdown cell lists all five.
  fix: Show all five, plus a copy-to-clipboard of the full record.
- POWER-USER-13 [P3] (Cell-cell interaction settings) More settings lists Seed above Permutations, easy to type into the wrong box
  ev: Scripted type of 200 into the second numeric box set randomState=200 not nPerms (effective.kwargs: nPerms 1000, randomState 200). Radius unit is px only.
  fix: Put Permutations first, next to Radius; accept microns when pixel size is known.
- POWER-USER-14 [P3] (Interaction 'By image' view) By-image heatmap prints only every other axis label (49 x 3)
  ev: shots/23-by-image.png and page text list rows 6-6, 6-4, 6-2, 6-0, 5-5, 5-3 ... (odd pairs missing).
  fix: Show all labels (smaller font/rotation) or a pair filter.
- POWER-USER-15 [P3] (Result column naming / marker chooser) Auto result-column names do not carry the settings (leiden_r1_2, leiden_r1_3) and the marker chooser has no paste/search
  ev: Three resolution-1 runs got leiden_r1, leiden_r1_2, leiden_r1_3 for different neighbour count/marker set/layer. Marker chooser: Select all, Clear selection, Only per marker, no list input; 7 markers took 9 clicks.
  fix: Suffix names with the distinguishing setting (e.g. _k30, _lineage) or leave the user's name; add a paste box for markers.
- POWER-USER-16 [P3] (Notebook demo data / harness) Pre-existing demo notebooks point their results at another session's scratch folder
  ev: Notebook nb_a425b9cf3e7d 'Immune landscape' shows 'results in /private/tmp/.../c6181176-.../scratchpad/demo/tables' (not this instance's data root). Review-harness artefact; flagged because a run in it would write outside the clone.
  fix: Harness: rewrite notebook JSON paths on clone (the instance.sh sed only covers the current session's path).
## principles
- PRINCIPLES-01 [P0] (tools.default_label, result storage, staleness) A second Spatial distance step overwrites the first one's result; the first stays "done" and its plots then mix the two
  ev: tools.py:694-697 names every distance result "spatialDistance" (interaction "spatialCooccurrence", compare "compareGroups") and _unique(base, taken) (tools.py:705) avoids only names in `taken` = obs columns (tools.py:828); these results live in uns, so the nam
  fix: Treat uns keys and every label recorded by a cell of the notebook as taken, so the second step becomes spatialDistance_2. Refuse a run whose label another cell 
- PRINCIPLES-02 [P0] (notebooks.py choice_defaults, scimapCells.js column field and Name groups mapping, tools.plan) A finished step's form switches its input to the newest column on its own; a rerun silently analyses something else (Neighborhoods would read its own output)
  ev: notebooks.py:447 recomputes choice_defaults on every view with tools.default_choice -> _latest (tools.py:1135-1158); scimapCells.js:442 shows that fallback as the selected value of a non-optional column field; tools.py:836-840 uses the same default at run time
  fix: Store the resolved input in cell.params when a step is added or first run; for a done step show the run's effective input. Never offer a step's own output as it
- PRINCIPLES-03 [P1] (views.VIOLIN (imaging default log=True), scimappro pl.violin interactive vs static) The on-screen violin puts log1p values on a log axis (logged twice, zeros dropped); the export draws them on a linear axis
  ev: Default imaging violin is layer raw, log=True (views.py:252-253, defaults :284). scimappro pl/violin.py:247 applies log1p to the values and :337 passes log=log to the spec, and _interactive/_render.py:1269-1270 sets yaxis type "log" when spec.log; the static p
  fix: One switch, one transform: when the values are log1p-transformed, draw a linear axis (fix in scimappro's Distribution render: type="linear" when values were alr
- PRINCIPLES-04 [P1] (figures.key / notebooks._set_key and _view_key, store result cache) Figures are cached by run id only, so a plot drawn before the data changed keeps being served as current
  ev: figures.py:66-68 key = fig:<run_id>:<FIGURE_VERSION>:<digest of display opts>; notebooks.py:1571-1578 builds it without the working file's stamp; drop_result_cache is called only on set_display, auto rerun and memory change (notebooks.py:685, 820, 2330). Obser
  fix: Add the working file's mtime_ns (work["mtime"]) and the cell's input digest to the figure and summary cache keys.
- PRINCIPLES-05 [P2] (views.TISSUE_POINTS, _scatter, CATALOGUE graph) Tissue maps and the PCA draw 40,000 cells with no word on the plot; on Xenium that is 16% of the cells
  ev: views.py:27 TISSUE_POINTS=40_000 passed as maxPoints (views.py:211, :566). scimappro pl/spatialScatterPlot.py:254 samples to maxPoints before the frame is built, and _interactive/_prepare.py:83-110 writes "drawing N of M cells" only when the frame exceeds the 
  fix: Put "40,000 of 247,636 cells shown (stratified sample)" in the plot note whenever maxPoints < cells in the image; offer "Draw all" (density layer).
- PRINCIPLES-06 [P2] (views.HEATMAP title, scimappro heatmap colour bar) The heatmap shows per-marker z-scores (-2.4..2.4) under the title "Mean expression by group" and colour bar "Mean expression in group"
  ev: views.py:270-271 title "Mean expression by group", standardScale column by default (views.py:222, :231). Observed cohort c_6b77b6df heatmap: cbar "Mean expression in group", zmin -2.449, zmax 2.449, zmid 0 (cohort_probe.txt line 6); same on Xenium ±4.47. Overl
  fix: Title and colour bar follow the scale - "Marker level relative to other groups (z-score per marker)"; "Mean expression" only when Color scale = None.
- PRINCIPLES-07 [P1] (Prepare marker drop, tools._quality_checks / nuclear_marker / nuclear_choices) Prepare's default drop of DNA1 silently switches off the faint-nucleus check; the Nuclear stain field then offers CD3...PD1
  ev: After default Prepare on tonsil_LSP1 the markers are 13 protein markers, no DNA1, while markers_dropped is [] (drive.py prepare result). tools.py:338-344 nuclear_marker finds no DNA-like marker -> None, so the dna filter (tools.py:400-405) is skipped. Observed
  fix: Keep nuclear channels available to QC even when dropped from analysis markers; when no nuclear channel exists, say "Faint-nucleus check skipped: no DNA channel"
- PRINCIPLES-08 [P1] (views.context splits, composition "grouped" view) "Grouped by a sample column" appears on a one-image notebook and groups by a QC intermediate (spatialOutlier_size)
  ev: views.py:120-122 treats any category column with 1 < n <= max(2, n_images) as a sample column, so with one image every two-valued column qualifies; views.py:401 defaults to splits[0]. Observed nb_a35b56793f16 composition c_802376f8: views offered ['stacked','c
  fix: Sample columns come from the notebook's sample table (samples.py) only, never from step outputs or QC columns; offer the view only with >= 2 images per group, a
- PRINCIPLES-09 [P2] (views VIOLIN, histograms, Two markers, SVG tissue, distance tissue) Gene and marker views open on the alphabetically first items (A2M, ACE2, ACTA2); the SVG map is titled "A gene in ..." and does not show the top-ranked gene
  ev: views.py:247 violin c.markers[:3]; :441/:513 histograms [:6]; :432-433 Two markers [0],[1]; :572-574 SVG tissue markers[0] with title fallback "A gene"; :465 distance tissue c.kinds[0]. Observed Xenium: violin "Spread of A2M, ACE2, ACTA2 by group", normalize h
  fix: Default to what the step found - the top spatially variable gene, each group's top markers, the most variable markers, the kind with the strongest distance sign
- PRINCIPLES-10 [P2] (views interaction matrix, scimappro pl.spatialCooccurrence summarizePlot) On a dataset the interaction matrix is an unweighted average of the images' scores, and nothing on the plot says so
  ev: scimappro pl/spatialCooccurrence.py:41, :112-113 summarizePlot=True averages per-image scores. Observed cohort c_99961e88 matrix: title "Neighbors against chance", note "7 x 7 pair(s)" for 3 images (cohort_probe.txt line 47); the distance matrix beside it does
  fix: Note "mean of 3 images (unweighted); see By image" and show the spread (e.g. hatch cells where images disagree in sign).
- PRINCIPLES-11 [P2] (palette assignment per column) Naming the clusters reshuffles every colour; the same cells change colour between Clustering and Name groups
  ev: Observed colors.py on Cohort overview: Clustering leiden_r0p6 cluster 0 (10,764 cells) = #0072B2; after Name groups that population is "CD4 T cells" = #CC79A7, and #0072B2 goes to the unnamed "5" (palette assigned by sorted category name). Within one column th
  fix: Carry colours through renames and merges (Name groups writes <column>_colors mapped from its source's colours).
- PRINCIPLES-12 [P3] (category order across scimappro plots) Within one Clustering step the tissue-map legend and Sizes order clusters 0,1,2...; the violin, stacked bars and interaction matrix order 0,1,10,11...
  ev: Observed Xenium c_59708baa: sizes x 0..11 numeric; violin traces 0,1,10,11..; tissue legend 0,1,2,3 (screenshot xen2-01-c_59708baa.png shows both orders in one step); interaction c_7297251c axes 0,1,10,11. The lexicographic order itself is UX's finding; the in
  fix: One category order function (natural sort, or cluster size) applied by restyle to every categorical axis and legend.
- PRINCIPLES-13 [P2] (views HEATMAP vs DOTPLOT/VIOLIN markers and layer) Two panels of one step read different markers and layers - the heatmap includes the DNA channel and reads X, the dot plot and violin drop it and read raw+log1p
  ev: views.py:231-235 heatmap passes no markers (all var) and layer X by default; views.py:108 drops nuclear names from c.markers used by dotplot/violin (:241, :247) whose layer defaults to c.layer=raw with log (:278, :284). Observed cohort c_6b77b6df: heatmap "7 g
  fix: One resolver for the markers and layer a step's expression views read, shared by every panel; the layer named on the plot.
- PRINCIPLES-14 [P2] (views interaction byimage axes and drill menu) The per-image interaction heatmap labels the image axis "Neighbour phenotype", and its drill entry "Only <image>" draws an error
  ev: views.py:477-479 declares axes {"x":"to","y":"from"} for a figure whose x is the image and y the pair ("5-5", "5-6"...). Observed cohort c_99961e88 byimage: xaxis title "Neighbour phenotype" over x tonsil_LSP1..3, yaxis "Phenotype" over pairs (cohort_probe.txt
  fix: Declare axes {"x":"image","y":"pair"} and map a pair click to from/to; retitle axes Image and Pair.
- PRINCIPLES-15 [P2] (scimappro pl.distPlot note, page plotly config) Every histogram says "drag the line to move the gate" although it has no line and cannot be dragged
  ev: scimappro pl/distPlot.py:352-353 always appends "drag the line to move the gate"; the page's plotly CONFIG (scimapFigures.js:41-47) has no editable/edits, and outside Gate no threshold is passed. Observed notes on quality c_34ca062a histograms and Xenium norma
  fix: Write the gate hint only when thresholds are drawn and the plot is the Gate step; elsewhere state what the histogram shows (layer, cells).
- PRINCIPLES-16 [P2] (quality perimage, composition stacked/counts/pies, Sizes, distance notes) Per-image views are the defaults on a one-image notebook - a single bar, a single pie, "averaged over images" of one image
  ev: Observed nb_a35b56793f16: quality default panel "Flagged cells per image", note "1 bar(s), 5 categories"; composition default "Share of cells", "1 bar(s), 9 categories"; neighborhoods Sizes "1 categories"; distance matrix note "median per image, then averaged 
  fix: With one image, default to a sorted bar of each category's share (with counts), drop image series and the Average control, and say "one image - descriptive only
- PRINCIPLES-17 [P2] (category palette for > 20 categories) Past 20 categories the palette switches to near-white pastels that disappear on the white tissue map
  ev: Observed Xenium c_59708baa (21 clusters) legend colours include #d5eae7 (9), #c6dec7 (3), #ead3c6 (4), #bec1d4 (10), #d6bcc0 (11), #9cded6 (8) (principles/xen_colors.txt); contrast against #ffffff is about 1.2-1.6:1. Screenshot xen2-01-c_59708baa.png: those cl
  fix: Use a palette whose every entry passes 3:1 against the plot background; past ~12 categories, highlight-one-and-grey-the-rest or a darker background for maps.
- PRINCIPLES-18 [P2] (distance tissue map, SVG tissue map, Across radii, dot plot colour scale) Colour bars and axes without meaning or unit - "spatialDistance:domain_0", "A2M", "Radius"; a diverging scale centred at 0.5 of a min-max value
  ev: Observed: cohort distance tissue colour bar "spatialDistance:domain_0" (cohort_probe.txt line 59); Xenium SVG map colour bar "A2M" (log layer not said, xen_probe.txt line 49); Across radii x axis "Radius" with no px/µm and 45 pair lines named "0::1" (POST draw
  fix: Every colour bar names quantity and unit ("Distance to nearest domain_0 (px)", "A2M, log1p normalized counts"); min-max scales use a sequential palette; Across 
- PRINCIPLES-19 [P2] (figures.computed, views radii) Across radii runs an analysis no record holds - fixed radii 20/50/100/200 and 100 permutations - and shows a call that cannot be rerun
  ev: figures.py:229-231 calls sp.spatialColocalization(radii=(20,50,100,200), nPerms=100, randomState=0) in memory, ignoring the step's permutations and coordinate unit; the panel's call text is only "sm.pl.spatialCooccurrence(adata, kind='scale', label='spatialCol
  fix: Record the compute call with the view (call text = both lines), use the step's permutations and the dataset's unit, and include it in the export when the view i
- PRINCIPLES-20 [P1] (views markers "ranked", results markers table) "Top markers of 0" lists markers that are lower in the group (negative scores) as its 3rd-5th top markers; "% of group" is 100.0 on every row
  ev: Observed POST .../c_84c2db05/draw {"view":"ranked","opts":{"group":"0"}}: CD20 274.59, CD45 102.93, PD1 -0.73, FOXP3 -12.64, CD31 -13.72 under the title "Top markers of 0". GET .../c_84c2db05/result: table column "% of group" = 100.0 in all 117 rows (imaging i
  fix: Show only positively enriched markers (score > 0 and logFC > 0), with "n of 5 markers are higher in this group"; drop "% of group" on intensity data or compute 
- PRINCIPLES-21 [P1] (scimapWorkspace.toast and its ~40 error call sites) Errors and refusals live only in a 4-second toast; Run all shows only the first refused step
  ev: scimapWorkspace.js:2368-2378 toast: role="status", removed after 4,200 ms. Error-only toasts include figure download failure (:1367), Run all refusal (:1565 shows only the first q.error), cancel failure (:1576), Across radii Compute failure (scimapViews.js:574
  fix: Errors attach to the step or panel they belong to (inline message that stays until dismissed or fixed), role="alert"; Run all lists every refused step on the st
- PRINCIPLES-22 [P2] (map legend card (embedding.legend on spatialScatterPlot)) The tissue-map legend card floats over the tissue and hides the cells beneath it
  ev: Screenshots xen2-01-c_59708baa.png (Xenium, legend covers the right end of the section) and coh-01-c_6b77b6df.png (cohort, legend covers the top-right corner of tonsil_LSP1). figures.py:161-162 attaches the legend; the plot area is not inset for it.
  fix: Reserve a legend column beside the map (or collapse the legend to a chip by default) so no data sits under it.
- PRINCIPLES-23 [P2] (notebooks.create workflow mode, routes.create_notebook, mode chooser modal) The "How would you like to work?" modal opens over a notebook with nine completed steps and covers its results
  ev: notebooks.py:48-57 says an agent's notebook starts Custom, but routes.py:155-160 passes no workflow_mode, so mode is None. Screenshot xen-01-c_59708baa.png: modal over the Clustering result of a 9-step finished notebook. UX already has the two-modals-on-a-new-
  fix: Ask for the mode only on a notebook with nothing but Prepare; a notebook with results opens in Custom with a non-blocking "Switch to guided" control.
- PRINCIPLES-24 [P1] (tools.columns_for("samples"), default_choice) Compare groups pre-selects the first sample column in table order - "patient" in the Tonsil cohort - i.e. it proposes comparing patients
  ev: tools.py:563-566 lists sample columns in the sample table's column order; default_choice (tools.py:1135-1158) has no produced column to prefer, so it returns choices[0]. /api/places shows the Tonsil cohort columns ["patient", "condition","timepoint"], so "pati
  fix: Never default the comparison column; ask "What do you want to compare?" listing columns with >= 2 images per group first, and exclude the replicate column (pati
- PRINCIPLES-25 [P3] (notebooks.NEW_STEP_PARAMS, quality field "edge") New Check quality steps flag edge cells (2% of cells here) through a hidden Advanced setting whose own default is off; Reset settings silently changes the result
  ev: notebooks.py:81 NEW_STEP_PARAMS {"quality": {"edge": True}} while tools.py:296 declares edge default False in group advanced; reset_params (notebooks.py:601-602) empties params. Observed c_34ca062a params {'edge': True}, kwargs dropEdge true, 1,180 edge cells 
  fix: One default in one place (the tool definition), shown on the card face with its count ("1,180 edge cells flagged - keep them").
- PRINCIPLES-26 [P3] (scimapViews.js notebook-wide image pick) Changing the image on one tissue map changes every tissue map in the notebook, including ones off screen
  ev: scimapViews.js:91-101 and :186-190 route every view's image control through window.ScimapImagePick ("One image for the whole notebook: every tissue plot follows"); nothing on the other plots says they changed.
  fix: Keep the image per panel; offer an explicit "Use this image everywhere" action, or show a "following notebook image" badge on followers.
- PRINCIPLES-27 [P3] (cluster result headline) "The smallest 0.0%" hides a 24-cell cluster
  ev: Observed Xenium c_59708baa headline "21 clusters across 247,636 cells. The largest holds 11.7% of cells, the smallest 0.0%." while clusters 18 and 20 hold 24 cells each (GET result groups). Screenshot xen2-01-c_59708baa.png.
  fix: Give counts for small groups ("the smallest, 18 and 20, hold 24 cells each - likely noise; consider merging").
- PRINCIPLES-28 [P3] (dot plot x axis) Dot plot marker labels run together at the default width ("CD20CD45CD68CD163FOXP3KI67PANCKSMA")
  ev: Screenshot lsp-01-c_56bbc8de.png (13 markers, default half-width panel); upright labels, no tilt (figures.py:285-292 tilts only axes it declares categorical; the dot plot's x axis type is null in the probe).
  fix: Apply the categorical-axis treatment (auto tilt, automargin) to every axis carrying names.
## qa-data
- QA-DATA-01 [P0] (cluster (Clustering)) Clustering pure noise (one population) reports 14 "clusters" with top markers and no warning
  ev: inputs/homogeneous.csv = 1,500 cells, every marker iid Normal(100,1), i.e. ONE population. python s01_import_formats.py homogeneous.csv -> Prepare, PCA (defaults), Clustering (defaults: Leiden res 1). Page (shots/homogeneous-cluster.png, text via page.mjs nb_2
  fix: After every clustering run compute a cheap separation check (silhouette on the PCA space or a two-seed / half-split ARI, scimappro tl.clusterQuality exists) and
- QA-DATA-02 [P1] (Prepare (CSV import)) A marker column with a few text cells ("n/a") is silently demoted to metadata and left out of every analysis
  ev: inputs/text_marker.csv: CD8 numeric except every 25th row "n/a". POST /api/tables then GET .../data/projects/text_marker: marker_names ["DNA","CD3","CD20","PANCK","CD68"], metadata ["CellID","CD8",...]. Prepare done, markers ["CD3","CD20","PANCK","CD68"], chec
  fix: When a column is mostly numeric (>90% parse) but has text, keep it as a marker candidate and raise a Prepare issue: "CD8 has 20 text values (e.g. 'n/a'); they w
- QA-DATA-03 [P1] (Prepare (CSV import)) Semicolon/decimal-comma CSV imports "fine" but Prepare fails with an empty, misleading error
  ev: inputs/semicolon.csv (sep ';', decimal ','). POST /api/tables -> 200, project columns read correctly (6 markers, roles CellID/X/Y). Prepare -> failed {"code":"invalid_input","message":"None of the 1 feature table(s) could be read:", "detail":{},"title":"That s
  fix: Read with the delimiter the preview sniffed (the preview already parses it) and decimal=',' when sniffed; otherwise refuse at import time with "This file uses '
- QA-DATA-04 [P1] (Prepare (no coordinates)) A table without X/Y cannot be prepared at all, so non-spatial analysis (clustering, markers, UMAP) is blocked
  ev: inputs/no_coords.csv (800 cells, markers, no centroid columns). POST /api/tables -> 200 (missing ["x","y"], status "X and Y not set"). POST .../cells/<prepare>/run -> 400 {"error":"invalid_input","message":"no_coords has no column marked as the cell x, y.","ti
  fix: Let Prepare run without coordinates and lock only the spatial tools with the reason "needs cell positions"; the message should say what is possible ("Clustering
- QA-DATA-05 [P2] (Prepare (non-finite values)) NaN/inf/negative values stop Prepare with a code-level message that misreads -5 as a sentinel
  ev: inputs/nan_inf_const.csv (CD3 2% NaN, CD20 1% inf, PANCK 3% = -5, CONST column). Prepare failed: "X holds 40 NaN or infinite value(s) and 65 value(s) at or below -1 ... io.readIntensityTable(log=True) takes log1p ... Flag those cells with sm.pp.flagInvalid (se
  fix: Plain message plus one-click fix: "105 cells have missing, infinite or negative values in CD3, CD20, PANCK. Leave those cells out (recommended) / treat as 0". N
- QA-DATA-06 [P0] (notebooks / working file (several notebooks on one project)) Notebooks on the same project share one working file; preparing in one silently wipes the others' results, which still show "Completed"
  ev: Project `rare`: nb_ae11d568fcc7 (s01: Prepare, PCA, Clustering leiden_r1), nb_4a9260a070fe and nb_82142d14d211 (s05) all have working.path = root/rare/scimap_analysis/rare.h5ad. Running Prepare in nb_82142d14d211 rewrites the file: GET /notebooks/nb_ae11d568fc
  fix: Give each notebook its own working file (name it after the notebook id, or copy-on-first-write), or lock a project's working file to one notebook and say so ("T
- QA-DATA-07 [P1] (cluster -> markers / composition / name_groups (repeat with other parameters)) Rerunning Clustering with a new resolution leaves every step below on the OLD clusters, without an outdated mark
  ev: s05 step 6: Clustering res 1 (leiden_r1, 10 groups) -> Find markers, Cell composition, Name groups on it. Then set_params resolution 0.2 on the SAME step and run: label becomes leiden_r0p2 (3 clusters). Markers, composition and name_groups stay state "done", s
  fix: When a step's output label changes on rerun, mark readers of the old label outdated with "Clustering now makes leiden_r0p2; this shows leiden_r1 (v1)" and offer
- QA-DATA-08 [P1] (guided workflow (skip)) Skipping "Check quality" and "Name the cell types" marks the guided analysis Complete with nothing analysed
  ev: python s04_guided_skip.py tiny40: Prepare, skip quality, skip identity -> workflow status "completed", reached 9, stages expression/composition/distance/interaction/neighborhoods = blocked, umap = available. Page sidebar: "Guided analysis | Complete" while ste
  fix: Do not count blocked stages as resolved for completion; show "Stopped early: 5 steps need cell types. Go back to Name the cell types". Make skipping a required-
- QA-DATA-09 [P1] (runner (large dataset, one queue)) One large Prepare blocks every notebook for >13 min; Cancel does nothing, progress stays at 0 %, the page hangs on "Reading the data…"
  ev: CRC copy (448,649 cells x 38 markers, 5 layers) split into 3 projects (see QA-DATA-10), Prepare (python s03_crc_split.py). After 10 min the job was at stage "Joining the projects" / progress {"stage":"writing h5ad","count":0,"total":87,"fraction":0.0}; server 
  fix: Run Prepare/convert in a subprocess (killable, does not hold the server's GIL), report per-element progress, and let small jobs of other notebooks run beside a 
- QA-DATA-10 [P0] (Add your cell table (POST /api/tables) - partially analysed AnnData) The partially analysed CRC file is refused as "3 images" named after a QC flag column; the only way in splits the section by QC category
  ev: POST /api/tables {path: CRC copy} -> 400 table_spans_images "b015_...h5ad holds 3 images in the column spatialOutlier_2_image_region (background, background_review, review); a project is one image." detail.images lists only spatialOutlier_2_image_region and sp
  fix: Never propose a column as the image column when its name or values look like a result (prefix of a known scimappro label such as spatialOutlier*, values like ke
- QA-DATA-11 [P0] (name_groups / composition / every step with a `source` column (tools.py:834-840)) When a step's chosen column is gone it silently runs on another column - Name groups applies cluster names to a different clustering
  ev: python s08_deleted_column_fallback.py (part 2). Clustering A (leiden_r1) and B (leiden_r0p3); Name groups source=leiden_r1, names {"0":"T cells","1":"B cells","2":"Tumour"}; Composition source=leiden_r1. Prepare again (wipes columns), rerun only B. Rerun Name 
  fix: Only use a default when the user never chose one. If params.source/by/replicate is set and the column is missing, refuse with "This step used leiden_r1, which i
- QA-DATA-12 [P2] (steps on tiny selections (<5 cells)) A 1-cell subset gives "done" clustering, UMAP, composition and a distance matrix of 0, and raw library errors elsewhere
  ev: python s07_empty_tiny_subsets.py: Subset Area>=299.8 -> 1 cell (named "Three cells"). On it: PCA failed "Eigenvalues did not converge"; Clustering done "1 group, 100%"; UMAP done n_total 1; Composition done 100%; Spatial distance done matrices {"rare 2": [[0.0
  fix: Set a minimum cell count per tool (e.g. PCA/cluster/UMAP >= 20 cells, spatial >= 10 cells per type) checked before running: "This data has 1 cell; clustering ne
- QA-DATA-13 [P2] (compare (Compare groups)) Unbalanced / under-replicated cohorts are refused correctly, but with jargon and no descriptive fallback
  ev: python s06_cohort_compare.py (Tonsil cohort, 135,000 cells): Compare by condition -> failed "Some groups have fewer than 3 replicates of 'imageid': {'reactive': 2, 'hyperplasia': 1}. That is a study-size problem, not a settings problem." title "That setting ca
  fix: Title "Not enough samples to compare"; say "reactive has 2 images and hyperplasia 1; a comparison needs at least 3 per group", and offer the descriptive alterna
- QA-DATA-14 [P3] (data objects (remove a subset other steps use)) Removing a data object leaves the steps that used it showing "done" until rerun
  ev: s07: POST /objects/remove {data_id: d_c_f801ec9b} -> 200; the 9 steps on it keep state done/failed, stale null. Rerun -> 400 precondition_missing "This step's data was removed from the notebook; choose other data for it." (clear).
  fix: Mark those steps outdated at removal with the same sentence, so the page shows it before a rerun.
- QA-DATA-15 [P1] (Prepare (dataset of images with different marker panels)) An image whose panel lacks one marker is dropped whole from every expression step; results then cover one of two images
  ev: inputs/two_panels.h5ad: panelA_um (1,500 cells, 6 markers) and panelB_px (1,500 cells, CD20 = NaN). python s10_two_panels.py h5ad: Prepare done, left_out {"cells":1500,"reason":"unmeasured or invalid values"}, issue "X holds 1,500 missing or infinite values - 
  fix: Detect "marker missing for a whole image" separately from scattered NaN: "panelB_px has no CD20. Analyse both images on the 5 shared markers (recommended), or p
- QA-DATA-16 [P1] (spatial tools (distance, interaction, neighborhoods) across images in different units) Images in different coordinate units are analysed with one radius and pooled, with no pixel size asked; distances differ 20x for the same biology
  ev: inputs/two_scales.h5ad (make_two_scales.py): identical tissue model, scaleA_um coordinates in um (extent 1,000) and scaleB_px x20. python s10_two_panels.py two_scales.h5ad: Spatial distance per image ranges A 4.3-94.6, B 89.4-1,874.7, both labelled distance_un
  fix: In Prepare compare each image's median nearest-neighbour distance; when they differ more than ~3x warn "These images seem to use different units" and ask for a 
- QA-DATA-17 [P2] (Prepare checks (table-only projects)) Every table-only project gets a false "Only 25% of cells land on its image" warning that also blocks Regions
  ev: tiny40/rare/dup_ids/text_marker/analysed imports: issue coords.off_image "Only 28% of tiny40's cells land on its image - The positions may be in another unit or frame. Choose other position columns" with blocks ["regions"]. The project has no image: config.jso
  fix: Size the blank frame from the table's coordinate extent at import (or skip the on-image check when image_kind is blank).
- QA-DATA-18 [P2] (CSV import (duplicate column names)) Two columns named CD3 are silently renamed to CD3 and CD3_duplicated_0 and both used as markers
  ev: inputs/dup_cols.csv (second CD3 is a constant 1.0). Import -> marker_names ["DNA","CD3","CD3_duplicated_0",...]; Prepare, PCA and Clustering use both; no issue raised (python s01_import_formats.py dup_cols.csv).
  fix: Raise a Prepare issue "Two columns are named CD3; the second was renamed CD3_duplicated_0. Keep one?" with a one-click drop.
- QA-DATA-19 [P2] (constant markers (PCA, Spatially variable markers)) Constant markers are never flagged; PCA "finds" components in constant data and SVG ranks constant markers "most organised first"
  ev: inputs/all_constant.csv (every marker = 50). python s12_tiny40_spatial.py: PCA done "4 principal components of every gene"; Clustering 1 group (100%); Spatially variable markers done "0 of 5 gene-sample pairs patterned ... most organised first: CD3, CD8, CD20,
  fix: Prepare issue for zero-variance markers ("CONST is identical in every cell; it is left out of PCA and tests"); drop NaN-statistic features from rankings instead
- QA-DATA-20 [P1] (region_enrichment (Cell types by region)) One hand-drawn ROI in one image yields "7 of 7 region-cell type pairs ... adjusted p below 0.05" with cells as the replicates
  ev: python s09_regions.py (tonsil_LSP3, one "QA Tumour" box, a 1-cell "QA Stroma" box and an empty box outside the tissue): headline "7 of 7 region–cell type pairs over- or under-represented at an adjusted p below 0.05, in ROI, each image on its own", rows with pv
  fix: For a single image label the test "within this image: cells as observations; does not generalise beyond this tissue" in the headline, and lead with effect size 
- QA-DATA-21 [P1] (gate (Gate on the data) on a table-only project) Gate on the data cannot save on a table-only project, and says "The viewer had nothing to bring back for gates."
  ev: python s11_gates_quality.py nb_1b9458313cc6 (project 'rare 2', CSV only): gate/setup -> savable false, why null; gate step with drafts {CD68: {"rare 2": {value: 4.92}}} -> failed "The viewer had nothing to bring back for gates." Cell types from gates then refu
  fix: Store notebook gates without a viewer round-trip for table-only projects, or lock the step with the reason ("Gating needs an image in Plexora; use Clustering, o
- QA-DATA-22 [P2] (error messages from library exceptions) Raw library errors and parameter names reach the user ("No objects to concatenate", "Eigenvalues did not converge", `roiColumn`)
  ev: s07: interaction "No objects to concatenate"; neighborhoods "Length of values (0) does not match length of index (1)"; PCA "Eigenvalues did not converge". s09: Expression between regions "No comparison had at least 2 ROIs on each side. Check `roiColumn`, `grou
  fix: Map exceptions per tool to plain sentences naming the cause and the fix; never pass through text from pandas/numpy; choose the title by error class (data too sm
- QA-DATA-23 [P3] (Data settings edit after analysis) Removing markers in Data settings marks only Prepare outdated; the 8 steps computed with those markers stay "done"
  ev: python s13_edit_markers_after.py nb_40acec5de0db "tiny40 4" (drop CD3, CD20): Prepare outdated "tiny40 4's data was edited."; PCA, Clustering, markers, UMAP, interaction, neighborhoods, distance, svg all state done, stale null; working markers unchanged until 
  fix: Mark the dependents of Prepare outdated immediately ("the data settings changed; prepare again"), using dependents().
- QA-DATA-24 [P2] (Prepare in place (user's own .h5ad)) A dropped .h5ad is used as the working file and written to (umap, uns) without telling the user
  ev: python s02_partial_h5ad.py analysed: working.mode "in_place", working.path = qa-data/inputs/analysed.h5ad. After UMAP the user's file has new obsm 'umap' and uns 'scimappro','spatialbridge' (anndata read). The Prepare card says only "analysed.h5ad 3,000 cells 
  fix: Say it on the Prepare card ("Results are written into analysed.h5ad itself") with "Work on a copy instead" as a one-click choice; default to a copy when the fil
## qa-state
- QA-STATE-01 [P0] (notebook engine (notebooks._finish) / any step that reruns) A good rerun after a failed attempt never marks the steps that read its column outdated; they keep showing the old result as current
  ev: qa-state/s01b_fail_same_label.py (output s01b_out.txt, notebook nb_1e3eefe6200c on tonsil_LSP1): Clustering (label mycl, res 1.0) -> Cell composition (reads mycl): 9 groups. Clustering rerun with method "nonsense" -> failed. Clustering rerun with res 0.3 -> do
  fix: In _finish compare against the last good result, not the last attempt: `previous = cell["run"].get("previous") if cell["run"].get("status") in ("failed","cancel
- QA-STATE-02 [P0] (Prepare data / working file shared across notebooks) Two notebooks on one project share one working .h5ad; Prepare in the second wipes the first's results and the first then reads columns it never made, all shown as done
  ev: Notebook A nb_8757f5703e28 (s01_fail_then_rerun.py) and notebook B nb_1e3eefe6200c (s01b) on tonsil_LSP1 both have working path root/tables/scimap_analysis/tonsil_LSP1.h5ad (GET /api/notebooks/<id> -> view.working.path, identical mtime). After B's Prepare + cl
  fix: Give each notebook its own working file by default (`<results>/<project>__<notebook-slug>.h5ad`), or keep the shared file but record in it an owner/revision att
- QA-STATE-03 [P0] (notebook engine (notebooks._reconcile) / app restart mid-run) A run killed while writing leaves its new column in the working file while the step shows the old version as done, with no word that anything was interrupted
  ev: qa-state/s03c_interrupt_step.py nb_6bed00b54077 cluster 2.5 '{"label":"clx"}' '{"resolution":2.0,"label":"clx"}' (output s03d_out.txt; Xenium ovarian, 247,636 cells). v1 (res 1.0) done in 6.6 s; rerun at res 2.0, server restarted 5.1 s in, stage "Writing the r
  fix: In _reconcile, for every cell whose job vanished: mark the orphan version record failed ("Plexora closed while this ran"), and if the run had reached a write (r
- QA-STATE-04 [P0] (version reuse (notebooks._reuse)) Rerunning with the shown version's settings "reuses" it without checking the file, so a result labelled resolution 1.0 is the resolution 2.0 clustering
  ev: qa-state/s04_rerun_after_interrupt.py right after S03d: settings set back to res 1.0 -> run: done in 0.1 s, version 3, cache {kind: reused, from: 1}; card now shows 38 groups; working file clx_params.resolution == 2.0. Cause: notebooks.py:1983 `if match is not
  fix: Verify before trusting: store a cheap fingerprint of the written column(s) in the run record (hash of codes + categories, or the `<label>_params` dict) and comp
- QA-STATE-05 [P1] (app lifecycle (plexora._lifetime / runner daemon thread) + errors.translate "busy") Stopping Plexora while a step writes leaves a deadlocked process holding the HDF5 lock; every later run on that data fails "The data is busy... Try again when it finishes" for ever
  ev: During S03d (s03c_interrupt_step.py, kill = instance.sh restart = SIGTERM, stage "Writing the result") the old server pid 70046 stopped listening but never exited: 25 min later still alive, holding Xenium_..._FFPE_outs.h5ad open (lsof fd 22r). `sample 70046` (
  fix: (1) On SIGTERM/quit: set a stop flag the runner checks (job.cancel_requested for the current job), wait a bounded time for it, then os._exit() after atexit work
- QA-STATE-06 [P1] (notebook page sync (scimapWorkspace.watchRecords / API.patch)) A second tab never sees edits made in the first; its Run button then runs settings its form does not show
  ev: qa-state/p04_two_tabs_track.mjs nb_2976b2cf0889 <cluster cell> (p04_out.txt). Tab A (its own page code window.__scimap.setParams + op add_cell) set Clustering resolution 0.2 and added a Marker expression step. Tab B polled for 20 s: cells unchanged (no express
  fix: Put the notebook revision in /api/stamp; when it moves and the change is not this tab's own, re-apply the view (keep an open form's unsaved fields and show "Cha
- QA-STATE-07 [P1] (sample metadata (notebooks.save_samples vs Plexora dataset record)) Sample metadata edited outside the notebook shows in the notebook's sample table but never reaches the data; analyses keep the old groups and nothing is marked outdated
  ev: qa-state/s06_sample_meta_outside.py (s06_out.txt, dataset "Tonsil cohort", nb_b80b744ad9e0). After Prepare, POST /datasets/64fc10a082ac {meta.samples: LSP3 condition hyperplasia -> reactive} (what the home page writes). GET /api/notebooks/<id>/samples now retu
  fix: Treat the dataset's samples as an input like gates: keep a digest of the samples the working file holds; in /api/stamp compare it with the record and, on a diff
- QA-STATE-08 [P1] (export (export._call_lines)) The exported script calls each step's main function with the arguments of its last preparatory call; it crashes (or silently runs other settings)
  ev: qa-state/s09_export_import.py nb_2976b2cf0889 -> s09_export/export_workflow.py. PCA & neighbours was run as pp.neighbors(nNeighbors=15, randomState=0, recompute=True) (run.effective.kwargs), but the export writes `sm.pp.neighbors(adata, layer='scaled', nComps=
  fix: Rename the loop variable (step_kwargs) and add a round-trip test: export every tool's script and run it on the demo table, comparing obs columns with the workin
- QA-STATE-09 [P1] (export/import .scimap (export.import_native)) A .scimap exported "with results" opens with no results, and an imported subset step keeps reading the ORIGINAL notebook's subset file
  ev: qa-state/s10_import.py results (s10_out.txt, s10b_out.txt): export_results.scimap (131 kB, holds results/summaries.json + columns.csv) imported as nb_4c72edc70715: every done step 'outdated' "Imported: run again", and every result card answers 400 "The working
  fix: On import: load results/summaries.json into the store and show those cards as "from the exported notebook (not recomputed here)"; remap `d_<old cell id>` data i
- QA-STATE-10 [P1] (notebook engine (notebooks._finish) / Cell composition, Marker expression) Summary steps record the column they read as their own output, so rerunning one marks every other reader outdated; two composition steps can never both be up to date
  ev: qa-state/s11_summary_steps_pingpong.py nb_2976b2cf0889 (s11_out.txt): two Cell composition steps (main data and a subset), both effective.label 'tabcl'. Rerunning the first marks Subset and the second composition "Cell composition was rerun at 00:58."; rerunni
  fix: Only mark readers of columns the run actually wrote (`_columns_made(run)` from the adapter's written list); skip tools with no `key` (summary-only). False outda
- QA-STATE-11 [P1] (notebook page (scimapWorkspace.flush) / connection loss) A settings change made while Plexora is unreachable is dropped for good; after reconnecting the form shows it, the server never got it, and Run uses the old value
  ev: qa-state/p06_backend_loss.mjs nb_2976b2cf0889 <cluster> (p06_out.txt; shots/qa-state/12-*.png). Server stopped: header "Disconnected" within 8 s (good). Resolution set to 0.77 while down: header "Not saved". Server restarted: header back to "Live" but still "N
  fix: Keep failed ops in `pending` and retry on reconnect (the "Live" transition already exists); while anything is unsaved, disable Run with "Not saved yet -- reconn
- QA-STATE-12 [P2] (View in tissue round trip (scimapWorkspace.leaveReturn/restoreReturn)) Back from the viewer restores only the scroll offset; open panels close (so the same offset lands elsewhere) and the viewer's Cell Explorer guide pops up over the notebook
  ev: qa-state/p07_view_in_tissue.mjs nb_2976b2cf0889 (p07_out.txt). Before: Clustering's history panel open, scrollTop 1006 (shots/qa-state/13-before.png). View in tissue -> viewer /tonsil_LSP2 with card "Clustering (tabcl) / Back to analysis" in 9.4 s. Back: scrol
  fix: Save the anchor step id and its offset (not a raw scrollTop) plus the open panels (history, settings, table sort, colour-by) in the return note and restore them
- QA-STATE-13 [P2] (viewer overlay (overlay.json, global)) One global overlay for every notebook -- another notebook's View in tissue silently replaces what this tab's viewer shows, and its Back to analysis then leads to the other notebook
  ev: qa-state/p08_overlay_two_notebooks.mjs + p09_overlay_reload.mjs (p08_out.txt, p09_out.txt). Tab A (S05, tonsil_LSP2) View in tissue -> overlay notebook_id nb_2976b2cf0889 "Clustering (tabcl)", 8 categories. Notebook B (dataset S06, includes tonsil_LSP2) POST .
  fix: Key the overlay per viewer tab (pass an overlay id in the viewer URL, store overlays per notebook) and let Back use the tab's own return note before the global 
- QA-STATE-14 [P2] (notebook page (deep link / guide resume)) Observed once -- a fresh tab opened on a notebook link ended up showing a different notebook (lsp11385 "Analysis") with a guide tour running
  ev: qa-state/p02_two_tabs.mjs (p02_out.txt): tab B opened /plugins/scimap/notebook/nb_2976b2cf0889 ("S05 two tabs", tonsil_LSP2); 12 s later its screenshot shows project lsp11385, notebook "Analysis", Spatial distance step, with "Guide - How this guide works 1/2" 
  fix: A notebook URL wins: a guide resumed on page load may only act on the notebook in the URL; a guide for another notebook offers "Continue the guide in <title>" i
- QA-STATE-15 [P2] (notebook engine (staleness, transitive)) Outdated marks do not propagate -- when Cell types goes outdated (gates moved), Cell composition built on it still says Completed until Cell types is rerun
  ev: qa-state/s07_gates_outside.py (s07_out.txt): gates changed via POST /plugins/gating/save_gating_list -> celltypes 'outdated' ("The gates changed in Gating since this ran.") but composition (reads ctypes) 'done', showing B cell 57.5% / T cell 42.5% from the old
  fix: In view(), derive a step's state from its inputs: if any step that produced a column it reads is outdated, show it as "Depends on an outdated step (Cell types)"
- QA-STATE-16 [P3] (Regions from the viewer (auto follow)) Following the viewer rewrites the current Regions version in place, so history can no longer show the regions an earlier downstream result used
  ev: s08_out.txt: ROI r1 reshaped outside -> Regions followed automatically (run.auto True) and stayed "v1"; Cell types by region marked outdated (good). notebooks.py:788-821 (`auto`: "replaces the current version instead of adding one"). The v1 record now describe
  fix: Record each followed change as a new minor version (v1.1) with the ROI fingerprint, so compare/history can show what changed.
- QA-STATE-17 [P3] (error messages (errors.translate) for a forced failure) A bad method value fails with a Python internal message
  ev: s01b_out.txt: Clustering with method "nonsense" (set via PATCH; the form would not offer it) -> failed, title "Something went wrong", message "local variable 'part' referenced before assignment (reference 12ade598)". The card adds "Nothing was written. The pre
  fix: Validate enum params in tools.effective (refuse with the allowed values); print "Nothing was written" only when the run never reached a write stage.
## ux
- UX-01 [P1] (guided sidebar (workflow progress)) Guided progress says "6 of 8 required steps done" right after Prepare; blocked steps count as done
  ev: New notebook on tonsil_LSP2, Guided, run Prepare only (s2.mjs, s4.mjs). Sidebar reads "6 of 8 required steps done · 2 optional" (ux/shots/07-after-prepare-1100.png). GET /plugins/scimap/api/notebooks/nb_69f66d6614b1 -> workflow.progress {done: 6, total: 8}; st
  fix: Count only done (and skipped, shown separately) toward progress. Blocked steps whose input a later guided step will make (here cell labels, from step 4) are "Op
- UX-02 [P1] (guided sidebar (step 3 "Name the cell types")) "Name the cell types — Done" shown before any cell type exists; the next five steps say "Requires cell labels"
  ev: Same notebook, after Prepare only. Sidebar: "Name the cell types / Done / From marker gates", then "4 Cell types from gates / Opens after step 2", "5 Check the labels by expression / Requires cell labels" (b.text() in s4.mjs output; shots/07-after-prepare-1100
  fix: A choose-stage is done only when the step it leads to has produced labels. Show "Gates found for N markers" as the status line of step 3 (a fact, not "Done") an
- UX-03 [P2] (all steps (state names)) One state, three or four names across the page
  ev: Step pill: done="Completed", outdated="Input changed", failed="Failed" (static/scimapCells.js:47-55). Plot sidebar: done="Done", outdated="Inputs changed" (static/scimapInspector.js:33). Guided list: done="Done", outdated="Data changed", failed="Did not finish
  fix: One dictionary in scimapKit.js used by all four: Done, Running, Queued, Failed, Needs rerun (outdated), Cancelled, Not run. "Needs rerun" says what to do; "Inpu
- UX-04 [P1] (guided analysis (auto-advance)) Finishing a guided step immediately covers its result with the next step's intro modal
  ev: Guided notebook nb_69f66d6614b1, step 2 Check quality, press Run (s5.mjs). 6 s later the result ("2,765 of 40,000 cells flagged ...", the plots and the pending decision "Leave flagged cells out") is dimmed under a "Step 4 of 10 / Cell types from gates" modal (
  fix: On finish, keep the user on the result. Turn the step foot's "Next: Step 4 ..." into the primary button (it is grey/disabled-looking while running) and open the
- UX-05 [P2] (guided notebook (first screen)) Three guidance systems at once; empty state tells a guided user to "Pick a tool on the left"
  ev: After Prepare in a guided notebook (s4.mjs text): left = "Guided analysis" step list; column = "Start an analysis / Pick a tool on the left ..." with 3 suggestion cards (Check quality, Name cell types, Cluster cells) and a "First analysis of an image ... Start
  fix: In guided mode drop the empty-state cards and the coach offer; show one line "Next: Check quality" with a primary button. Keep the coach (Guide) only in Custom 
- UX-06 [P1] (failed step) Failed step says "That setting cannot be used" over a raw pandas error, four times
  ev: Notebook nb_96a926e03969 (synth, 64 cells), step 08 Cell-cell interaction, expanded (expand.mjs; ux/shots/31-synth-c_77d81559-open.png). Box: "That setting cannot be used / No objects to concatenate / Retry / Settings / Nothing was written." History rows v1, v
  fix: Map unknown exceptions to "This step stopped with an internal error" + one-line cause in plain words when known (here: too few cells within 30 px for any pair),
- UX-07 [P2] (plot sidebar (inspector)) Right-hand sidebar opens by default with nothing in it and a third copy of the step list
  ev: Every notebook at 1440x900 opens with the inspector showing "NOTEBOOK / Analysis 2 / Select a plot to customize it / Steps (same list as the column) / Data 40K cells" (ux/shots/08-quality-configured-1440.png, 20-cohort-c_6b77b6df.png). With the guided or tool 
  fix: Start closed; open it when a plot's Customize is pressed. Drop the Steps list from it (the column and the left list already are the outline). Keep Data as a hea
- UX-08 [P3] (guide coach pill / card) Guide coach pill and card are violet (#62548C) inside the notebook
  ev: ux/shots/31-synth-c_77d81559-open.png bottom-left "Guide · How this guide works 1/2" lilac pill. client/src/css/main.css:18316 --plx-tut-brand: #62548C; :18343-18361 recolours .plx-guide-pill and .plx-guide-card with rgba(98,84,140,..) and border #C6BCDD.
  fix: Inside the Analyze page use the notebook palette (#2B324B primary, neutral greys) for the coach.
- UX-09 [P0] (ST clustering (Xenium)) Xenium negative-control probes are clustered on and fill the cluster heatmap; a real gene (DNAAF1) is dropped as "DNA"
  ev: New notebook on Xenium_V1_Human_Ovarian_Cancer_Addon_FFPE_outs, Custom; Prepare -> Normalize -> PCA & neighbours -> Clustering, defaults (s10-s12.mjs; 9 s, 4 s, 19 s, 8 s). Clustering settings before run: "Genes 540 of 541 / DNAAF1 left out". Result head: "541
  fix: Prepare marks Xenium control features (NegControlProbe_*, NegControlCodeword_*, BLANK_*, UnassignedCodeword_*) as metadata, not features, and says so in Review 
- UX-10 [P1] (tool list (blocked tools, "Add it")) Clicking a blocked tool silently adds a different step; on Compare groups it adds a second Prepare data to a prepared notebook
  ev: Cohort overview (nb_71f0ffbb318d, 9 steps done): click "Compare groups" (row says "Requires a sample column, such as condition, in Prepare data / Add it") -> a new step "11 Prepare data / Not run / Not prepared yet / Continue setup" is appended (ux/shots/40-bl
  fix: A blocked row opens a small popover: "Clustering needs normalized counts. [Add Normalize]". Never add a second Prepare: route to the existing Prepare's sample-d
- UX-11 [P1] (ST empty state / guide offer) ST notebook's start cards are imaging cards (2 of 3 disabled) and never name the real next step, Normalize; the offered guide is "First analysis of an image"
  ev: Xenium after Prepare (ux/shots/63-xenium-notebook-1440.png): cards "Check quality", "Name cell types - such as CD3+ is a T cell" (disabled), "Cluster cells - by marker expression" (disabled); coach offer "First analysis of an image". Tool list shows "Requires 
  fix: Start cards follow the data: for counts data "Normalize" (primary), "Check quality", then Clustering once normalized. Offer the ST guide on ST data. In the tool
- UX-12 [P2] (cross-screen wording (markers / genes / features)) ST data is called genes, features and markers on consecutive screens
  ev: Xenium Prepare summary "Features 541" (s9.mjs); Prepare step head "247,636 cells · 541 markers"; tool list "Gene expression", "Spatially variable genes"; Clustering settings "Genes 540 of 541"; Clustering result "541 of 541 markers", heatmap "21 group(s) x 541
  fix: One noun per modality from the server (genes for ST, markers for imaging) used by every label, summary and axis.
- UX-13 [P2] (cross-screen wording (cell groups)) The same thing is called group, cluster, category, phenotype, cell labels and cell types
  ev: Clustering result "7 clusters", plot "Mean expression by group", y-axis "Categories" (ux/shots/20-cohort-c_6b77b6df.png); interaction plot axes "Phenotype" / "Neighbour phenotype" (20-cohort-c_99961e88.png); blocked reason "Requires cell labels"; tool "Cell ty
  fix: Plot axes use the column's display name ("Cell type", "Cluster", "Neighborhood") instead of Categories/Phenotype; neighborhoods are labelled "Neighborhood 1..5"
- UX-14 [P2] (cross-screen wording (going to the viewer)) Five names for opening the image viewer
  ev: Header "Image viewer"; step foot "View in tissue" (static/scimapCells.js:1018); step head icon "View in the image viewer" (scimapCells.js:156); UMAP "Open in viewer" (20-cohort-c_5ee61c2a.png); Gate step "View in viewer" (50-gate-1440.png); tool list "Gate in 
  fix: "View in tissue" for every result-to-image jump (it says what you will see); "Image viewer" only for the header button.
- UX-15 [P2] (result plots (all steps)) Plot subtitles and axes show internals ("7 bar(s), 3 categories", "imageid", "leiden_r0p6", "Share of bar (%)", "view")
  ev: ux/shots/20-cohort-c_6b77b6df.png "7 group(s) x 14 marker(s), 135,000 cells", colorbar group "view"; composition "3 bar(s), 7 categories, 135,000 cells; hiding a category renormalises the rest", x-axis "imageid", y "Share of bar (%)"; quality "1 bar(s), 5 cate
  fix: Subtitle = what the plot shows in a sentence ("Share of each cell type per image"); axes use display names (Image, Cluster, % of cells); drop "made with scimap"
- UX-16 [P1] (interaction (Cell-cell interaction result)) Interaction result has no sentence and no direction key; a beginner cannot read the -1..1 heatmap
  ev: Cohort overview step 07 (ux/shots/20-cohort-c_99961e88.png): text is only the experimental-unit line; heatmap "Neighbors against chance", colorbar "co-occurrence" -1..1, axes "Phenotype"/"Neighbour phenotype". Clustering, composition and neighborhoods all star
  fix: Lead sentence from the result: "Strongest together: CD4 T cells with CD4 T cells; most apart: B cells with Epithelium (vs. shuffled labels, 200 permutations)". 
- UX-17 [P2] (step footer at 1440 (View in tissue, Suggested next)) At the default 1440 layout the step footer collapses to an unlabeled image icon and "Next ▾"
  ev: Cohort overview with tool list + plot sidebar open, UMAP and interaction steps: footer shows a bare image icon and a dashed "Next ▾" (ux/shots/20-cohort-c_5ee61c2a.png, 20-cohort-c_99961e88.png). With the plot sidebar closed the same footer reads "View in tiss
  fix: Closing the plot sidebar by default (UX-07) fixes most of it; also keep the "View in tissue" label down to a 560 px column and fold only the suggestions.
- UX-18 [P2] (header data bar at 1100) At 1100 px View data, Regions, Subset, Data settings and Save data become five unlabeled icons
  ev: ux/shots/21-cohort-c_6b77b6df-1100.png and 08-quality-configured-1100.png top bar.
  fix: Keep labels for Subset and Regions (actions that change the analysis); fold View data, Data settings, Save data into one "Data ▾" menu next to the "All cells" p
- UX-19 [P3] (tool list "Add it" links) "Add it" is a blue link (#0369a1), against the no-blue-links rule
  ev: ux/shots/63-xenium-notebook-1440.png (seven blue "Add it"); static/scimap.css:806-807 .sm-tool-link color var(--accent-channel-strong) = #0369a1 (scimap.css:30). Step selection outline is also light blue (41-data-picker.png steps 10-11).
  fix: Use --sm-primary (#2B324B) text with underline-on-hover; neutral grey selection ring.
- UX-20 [P3] (configured step (every tool)) Every step shows "Result name" (a column id such as spatialOutlier) and "Runs on this computer, one step at a time" to everyone
  ev: ux/shots/08-quality-configured-1440.png: "Result name spatialOutlier" between the real settings and More settings; foot hint "Runs on this computer, one step at a time". server/tools.py:121,137,163 list "Result name" as a main field; scimapCells.js:564,581 def
  fix: Move Result name into More settings; drop the hint (show where a step runs only when it is remote).
- UX-21 [P3] (notebook title bar) Title meta prints the full results path ("results in /private/tmp/.../scimap_analysis") under every notebook title
  ev: ux/shots/08-quality-configured-1440.png, 63-xenium-notebook-1440.png (path truncated mid-way).
  fix: "2 steps" only; the folder lives in the notebook menu ("Show results folder").
- UX-22 [P2] (new notebook (chooser + intro)) A new notebook stacks two modals over a half-done Prepare screen before the user has seen anything
  ev: ?project=tonsil_LSP2&new=1 (s2.mjs): Prepare opens on step 4 Review, the "How would you like to work?" dialog covers it (ux/shots/02-chooser-1440.png); choosing Guided opens a second dialog "Step 1 of 10 / Prepare the data" (03-guided-prepare-1440.png) whose "
  fix: Ask Guided/Custom on the landing card (before a notebook exists), then show Prepare with the intro's three lines inline at its top, no second modal. Custom does
- UX-23 [P3] (Prepare (re-entry)) Reopening an unprepared notebook lands on Columns (step 2) although the first visit opened on Review (step 4) with all steps checked
  ev: nb_69f66d6614b1: first open shows the stepper Data/Columns/Preprocess done and Review active (02-chooser-1440.png); after entering Columns edit and reloading, it opens on "Map the columns" with Next greyed while "Reading the data…" stays visible ~6 s (05-prepa
  fix: Reopen where the user left (Review if every answer is in place); keep Next enabled once the columns are read.
- UX-24 [P3] (data picker ("All cells")) The data picker opens a one-option menu titled "Data new steps start on"
  ev: ux/shots/41-data-picker.png; b.eval text "Data new steps start on / All cells · 135K cells".
  fix: Show the chip as plain text until a subset or region exists; title the menu "New steps use"; add a last row "+ Make a subset…" so the menu is the way to subsets
- UX-25 [P3] (plot sidebar open (Customize)) Opening Customize makes the heatmap overflow its card (right columns cut), and the "Figure Builder" button is clipped at the window edge
  ev: Cohort overview, Clustering, Customize on "Mean expression by group" (s7.mjs): ux/shots/43-inspector-open-plot.png shows the heatmap running past the card's right border (DNA1, KI67, PANCK gone) and the foot "Figure Builder" touching the viewport edge.
  fix: Reflow plots after the sidebar's width transition ends (transitionend), not on a fixed 220 ms timer; give the foot buttons a 16 px right inset.
- UX-26 [P3] (history rows, gate scatter) Text collisions in history rows and the gate scatter axis
  ev: ux/shots/31-synth-c_77d81559-open.png history: "From leiden_r1 · Radius 30 px · 1000 per12:54" (settings run into the time); 50-gate-1440.png: CD8 y-axis title reads "CD" under the "4.35" gate tag.
  fix: Ellipsis the settings column with a fixed time column; offset the gate value tag from the axis title.
- UX-27 [P2] (clustering result (ST and imaging)) Cluster plots are hard to read at ST scale - 541-gene heatmap, lexicographic cluster order (0,1,10,11,...,2,20,3)
  ev: Xenium Clustering (ux/shots/70-xenium-clustering-done.png): one heatmap with 541 columns, ~60 labels legible; "Cells per group" x-axis 0,1,10,11,...,19,2,20,3,...,9 (s12.mjs text). Imaging cohort heatmap rows clustered 2,1,6,4,5,0,3 with no dendrogram (20-coho
  fix: For >40 features show the top 3-5 markers per cluster (dot plot), full matrix behind Customize; sort cluster ids numerically; when rows are reordered say "order
- UX-28 [P3] (viewer overlay from View in tissue) View in tissue opens the viewer with the overlay column named "scimap", not the step
  ev: Cohort overview, Clustering, View in tissue (s7.mjs): Cell Explorer "OVERLAY COLUMN scimap / 7 categories" while the return bar says "Clustering (leiden_r0p6)" (ux/shots/45-view-in-tissue.png). Back to analysis returns to the same notebook (46-back-from-viewer
  fix: Name the overlay column after the step and its result ("Clustering · leiden_r0p6", or the named groups when Name groups ran).
- UX-29 [P3] (brand and spelling) "Scimap Pro" (82 strings) vs "SCIMAP Pro" (5, incl. the brand mark); "neighbours" vs "neighbors" in one step
  ev: grep static/*.js: 82 x "Scimap Pro", 5 x "SCIMAP Pro". PCA step: tool "PCA & neighbours", setting "Neighbors", result "15 nearest neighbours" (s11.mjs text). Interaction axis "Neighbour phenotype" under a plot titled "Neighbors against chance".
  fix: One spelling each (SCIMAP Pro; US "neighbor") across client copy and adapter plot titles.
- UX-30 [P2] (Compare groups (blocked on a dataset that has sample columns)) Compare groups says "Requires a sample column, such as condition" on a dataset that already has patient/condition/timepoint
  ev: Tonsil cohort datasets.json meta.samples columns [patient, condition, timepoint]; GET notebook nb_71f0ffbb318d availability.compare {enabled: false, reason: "Requires a sample column, such as condition, in Prepare data"}. Re-entering Prepare shows "Sample deta
  fix: Reason names the fix: "Sample columns (condition, patient, timepoint) were added after Prepare. [Prepare again]" - one click to the existing Prepare's Review.