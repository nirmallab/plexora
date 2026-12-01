# Analyze notebook redesign: proposal v2 (after the round-4 attack)

Sources: `consolidated.yaml` (188 findings, 13 P0; RC-1..12; owner decisions D1..D10), `principles.yaml` (PR-1..7, 38
acceptance checks), `r1/owner.yaml` (OWNER-01..06, OWNER-REQ-01..05), round-4 attacks in `r4/` (74 attacks, 36 uncovered
items). v1 is in git history of this file's first write; v2 changes are marked **[r4]** with the attack id.
Plan of record: `~/.claude/plans/pasted-content-id-5ce8-plexora-purrfect-cat.md` (this revises its Stages 4-6).

Owner answers (2026-11-29): **D1** radio "Make a copy of the data / Use the same data" when the data already has a working
file; radio "Overwrite (default) / Keep both as `<name>_<date>_<time>`" when a column is already present. **D2** view cards
stay in the right sidebar, sidebar open by default, a card replaces the plot. **D3** gated dot plot variant on imaging.
**D5** scatter tools collapsed behind "Select cells", drawn labels recorded as steps. D4, D6-D10 pending.

Keep (uncontested): one serial runner; NEW_STEP_PARAMS; Compare's replicate gate; the unit line; coexisting
resolution-named labels; conservative outdating on gate change; the "does not do yet" module; agent/legacy notebooks
start Custom. **Rule: SCIMAP Pro does every read, analysis and write; Plexora orchestrates** (owner).

Round-4 verdict, all four reviewers: *build with changes*. The direction (derived state, transactional writes, per-run
provenance, effect-first results, one export path) holds. v1 rebuilt in Plexora what spatialbridge's workspace and the
SCIMAP Pro ledger already provide, and promised provenance and statistics the code underneath cannot deliver. v2 moves
those to the layers that own them.

---

## A. Server foundations

### A0. Lineage seam first **[r4 ARCHITECT-R4-03/13]**
New `server/lineage.py` wraps every place that reads or writes staleness today (17 server sites, 16 client sites,
`_reads/_readers/_finish/_identity/_reuse`, 4 copies of the reader rule - ARCHITECTURE-R2-05) with **unchanged behaviour**
and lands first with the suite green. Every later step swaps the inside of this seam. Wire values stay
(`stale`, run_all state names); new fields are added (`state`, `cause`), never renamed. `tools.migrate` + a SCHEMA_VERSION
bump migrate legacy runs: a run with no tokens shows its old state plus "Not verified" until rerun or confirmed.

### A1. Data facts from SCIMAP Pro, not a new Plexora contract **[r4 ARCHITECT-R4-10, COMP-R4-02, ADVQA-R4-15, BEGINNER-R4-04]**
- No `contract.py`. `sm.ai.facts` plus the SCIMAP Pro readers' own record become the single source; `facts.py` and the
  `plexora_analysis` record read from it (today facts.py says px while working.py says um).
- **Coordinates:** the unit comes from the reader record or image metadata, never from a ratio (NN spacing / sqrt(area) is
  unit-free: 0.80 in both um and px). Plausibility: median nearest-neighbour spacing in um must fall in 3-30 um, computed on
  **all** positions before any sampling. Out of band -> ask once, with a picture of cells at both scales, never refuse.
  Multi-scale cohorts get micrometre coordinate columns for every spatial call (QA-DATA-16: pixel size per image).
- **Matrix kind per layer** (`counts` / `log` / `intensity`), recorded by the reader, feeding pseudobulk (COMPUTATIONAL-07),
  expression views and markers (INTERPRETATION-09, COMPUTATIONAL-15).
- **Feature roles** by one SCIMAP Pro reader rule (B): controls (Xenium NegControl*/BLANK*/unassigned; CosMx and MERSCOPE
  readers stop dropping theirs; Visium has none) move out of X into `obsm["controls"]` *inside SCIMAP Pro*. One nuclear
  rule; RNA symbols never nuclear. Per-image marker availability (QA-DATA-15).
- **Images and samples:** a QC flag column is never taken as the image column (QA-DATA-10). Sample columns only from Sample
  details or a declared column.
- **One "Here is your data" card** replaces Prepare's string of expert questions **[BEGINNER-R4-05/06]**: images, cells,
  unit, matrix kind, controls set aside, existing results found (adoption, plan 4.5) - each pre-filled, editable, confirmed
  once.

### A2. Graph and read tokens from what actually ran **[r4 COMP-R4-01, ADVQA-R4-09, ARCHITECT-R4-01/02]**
- `graph.yaml` + `graph.py` as in plan 4.1-4.3 (needs/uses/reads/gives/next/alternatives/not_for; downstream computed).
- **Reads are recorded at run time by SCIMAP Pro, not predicted from `tools.effective`.** `tl.cluster`/`tl.umap` decide at
  run time between the stored graph and X_pca and can rebuild `obsp['connectivities']` unasked. B makes the ledger's
  resolved stage reads/writes/aliases public (`_lineage.readKeys`, `_incremental._stamp`) and Plexora stores them per run.
- Plexora stops triggering implicit rebuilds: `recompute=True`; Clustering on chosen markers or a layer uses
  `useGraph=False` or builds its own `graphKey='connectivities_<label>'`; UMAP on a layer `useRep=None`; the chip is worded
  from what SCIMAP Pro reports (COMPUTATIONAL-03, QA-R2-02).
- **Token = spatialbridge content stamp of the slot + the producing step and its `result_of`.** A content stamp changes when
  the Regions auto-rerun rewrites regions under the same run_id, and does not change on Reuse or an identical rerun, so
  readers are not outdated by a no-op. Writes come only from the bridge commit / the adapter's `written` list; tools with
  no output key write nothing (QA-STATE-10).
- Keys: `(file_id, data_id, slot, name)` everywhere, including `_producer` and reuse identity (ARCHITECTURE-R2-01).
- **A read names its producing step** **[ADVQA-R4-08]**: if Clustering is rerun at another resolution and now writes
  `leiden_r0p5`, readers pinned to `leiden_r1` show *Out of date - "Clustering now writes leiden_r0p5: Switch / Keep"*.
- **Derived state** for every cell (queued/failed/cancelled included): Done / Out of date / Needs fixing, with a cause.
  **Keep** is stored as *accepted tokens* (the user's "keep as is", `gates_kept`), so derivation honours it.
- Match-marker choices, gate thresholds per marker, sample metadata and hand-drawn labels are slots too
  **[BEGINNER-R4-08, POWER-USER-R2-01]**.
- Guides are routes over this graph (RC-12); a refused step offers its unlocking step.

### A3. Two-phase commit on the bridge, no new stamp store **[r4 ADVQA-R4-01/02, ARCHITECT-R4-01/09]**
- No `uns['plexora_stamps']`. spatialbridge already keeps per-section content stamps, a revision, a pending marker,
  external-write detection and a lease; every Plexora writer (steps, Regions, gates, viewer plugins, the agent's
  `scimappro.*` tools) commits through it.
- Streamed SCIMAP Pro writes go straight into the file, so "one flush" is impossible. Instead: `keep_current` (copy of the
  outputs about to change) -> bridge **pending `writing:<run>`** marker -> calls -> **commit** with content stamps. A run that
  dies leaves the pending marker; startup reconcile restores from the kept copy and marks the run Interrupted
  (QA-STATE-03). Where the filesystem allows (APFS clonefile, reflink), large outputs use clone-and-swap instead.
- Reuse, views, figure cache, exports and Make current verify content stamps; mismatch = "not in the file" -> recompute
  (ARCHITECTURE-03, PRINCIPLES-04).
- `_keep_current` and Make current check the stamp before saving or restoring; a mismatch marks the version "not
  restorable - changed by <notebook/tool>" **[ARCHITECT-R4-06]**. Kept versions include layers and graphs (ARCHITECTURE-05).

### A4. Working files (owner D1), made safe **[r4 ADVQA-R4-05/07, ARCHITECT-R4-04/06, BEGINNER-R4-01/02/03]**
- **New notebook on data that already has a working file:** radio *Make a copy of the data* (default) / *Use the same
  data*, with one line each: "Results in other notebooks stay as they are" / "Notebooks share results; a change in one can
  change the other". Copies are made eagerly with a **fresh bridge workspace id** written before the first `ensure()`
  (otherwise the bridge treats the copy as the original). The first notebook on new data also gets its own copy; in-place
  on the user's own .h5ad is an explicit opt-in under an exclusive lease, named on the data card (QA-DATA-24).
- **Column already present:** radio *Overwrite* (default) / *Keep both - save as `<name>_<yymmdd>_<hhmmss>`* (seconds, so two
  in one minute cannot collide). Shown **only on a real clash**: the name exists and was not written by this step's own
  previous run (another step, another notebook, or the imported file). A step's own rerun overwrites its own output as
  today. *Keep both* creates a **sibling step** with the new name; downstream steps keep reading the original and say so.
- **Imported columns are run 0** (versioned, kept), so *Overwrite* on a column that came with the user's file is
  reversible **[BEGINNER-R4-02]**.
- **Shared file:** a file-level registry (from the bridge) of which notebook reads and writes each slot is checked before
  any delete, drop, restore, reuse or label undo, so one notebook never deletes or restores over another's data
  **[ADVQA-R4-05]**. A notebook's state is judged against its own runs; when the cause is another notebook the action is
  *Make own copy*, not *Rerun* (no ping-pong). Run all reserves the file for its whole sequence so two Run-alls cannot
  interleave **[BEGINNER-R4-03]**. Prepare on a shared file asks first.
- Sample and gate revisions become context-level (one per file), so every notebook on the file sees them.
- Overlay records and selections are keyed by cell identity (image + cell id) + bridge workspace id + revision, per
  notebook and data object (ARCHITECTURE-14, QA-STATE-13).

### A5. Pinned inputs and defaults (RC-5)
As v1: defaults defined once, resolved at first run and pinned (marked default); no drift; a step never offers its own
output; Compare's group column and replicate pre-filled and confirmed once. Plus: a step's data scope follows its
producer's data object (BEGINNER-02), and a step whose data differs from the latest filter says "Includes N cells you left
out in step X" (BEGINNER-03).

### A6. Every write is a run (RC-6)
Pseudo-steps **Label cells** and **Sample details** (versions, lineage, history, export). Sample details writes every data
object of the notebook (ARCHITECTURE-09). Region columns written only by a Regions run. Across radii recorded. Gate
thresholds stored with the Cell types run. A Label cells run carries `drawn_by_hand`, read by A7 **[BEGINNER-R4-12]**.

### A7. Results contract and headlines **[r4 COMP-R4-03..11]**
- **Replicate = the pinned replicate** (patient where it groups images), never "the image" by default.
- **Significance only when the test actually run can reach it:** each test reports its own `min_p`; if `min_p > alpha` the
  result describes ("3 patients per group cannot show a difference at p < 0.05 with this test") and never reads absence as
  sameness. Tests are tie-exact full-enumeration permutation tests with a k-arm version (scipy's "exact" ignores ties:
  0.114 vs true 0.0857).
- **Effect measure per tool:** composition = log share ratio per arm vs a pinned reference arm, with Hodges-Lehmann
  intervals from test inversion (no percentile bootstrap at small n); markers = AUROC + log fold change with a pseudocount
  scaled to the data; 3+ arms = per-arm effects vs the reference.
- **Interaction** (COMPUTATIONAL-01/02, BIOLOGIST-07): colour = SCIMAP Pro's stored per-image log2((o+1)/(e+1)), median over
  images; pairs with e < 3 or o < 3 hatched (derived: -ln 0.05 ~ 3); symmetric pairs counted once on radius graphs;
  self-pairs marked; the null stated plainly: "labels shuffled over the whole image, positions kept".
- **Distance** gets a label-shuffle expected nearest distance and observed/expected (B) (BEGINNER-09, COMPUTATIONAL-14).
- **SVG:** a control-probe floor where controls exist (Xenium); elsewhere rank by Moran's I with no null claim
  (INTERPRETATION-11).
- **Hand-drawn groups:** tests on a `drawn_by_hand` label carry "groups drawn by hand on this data - describes, does not
  test" (owner D5).
- One headline generator: effect first, p as a gate, unit line in words ("1 image, 247,636 cells - describes this image").

### A8. Views: predicates and one resolver
As v1 (view predicates over the facts; one resolver for markers, layer, natural group order, colours, labels shared by
every panel and the export; primary view answers the whole question; imaging dot plot only as the gated
"% of cells above the gate" variant when sizes vary). The resolver produces one **view spec** that the page, Figure
Builder and the export all draw from.

### A9. Export, split in two **[r4 ARCHITECT-R4-12, ADVQA-R4-11]**
- **A9a now:** the script = stored effective calls per run (most of it exists in `export._call_lines`), with dtype cast,
  labels and sample metadata, outdated runs commented. Import remaps step ids and data paths, drops tokens whose file id
  is foreign (those steps show "from the exported notebook"), round-trip test export -> import -> view (QA-STATE-09).
- **A9b after C5:** figure export drawn from the A8 view spec (items, order, point size, area scaling, size from item
  count) - fixes OWNER-01 / INTERPRETATION-05 at the root. Until then, a stop-gap passes the spec's figsize and point size to
  the matplotlib call.

### A10. Runner and client sync
Keep one serial runner. Atomic enqueue; cached figures served from per-run artefacts without the runner; write jobs commit
their own bookkeeping; Cancel works during Prepare; shutdown path (stop flag, bounded wait, exit) and an honest busy
message (QA-STATE-05). Every op and Run carries the document revision (store.save already takes `expected_revision`); a
conflict reloads the form; failed ops stay pending and Run is disabled while anything is unsaved (QA-STATE-06/11).

### A11. Agent API **[r4 ARCHITECT uncovered]**
`capabilities.py` and the MCP `scimap_*` tools get the same fields (state values kept, `invalid` and `cause` added), the
copy/same and confirm parameters, and the agent's `scimappro.*` purposes say they write the project's file.

## B. SCIMAP Pro (branch feature/notebook-graph)
1. Public `sm.ai.existing`, `sm.ai.prerequisites`, marker resolution with **closest-match suggestions** (today the resolver
   returns only resolved/ambiguous/unresolved/collisions) and coverage (OWNER-REQ-02/03).
2. Public resolved-reads ledger (`readKeys`, content `_stamp`, aliases) per call; registry `reads` (tl.cluster reads obsp).
3. Readers: one control-feature rule for Xenium/CosMx/MERSCOPE (stop dropping), controls into `obsm["controls"]`,
   coordinate unit and matrix kind per layer in the reader record.
4. Statistics: tie-exact permutation tests with k-arm `min_p`; effect measures above; no percentile bootstrap below n = 5;
   spatialDistance label-shuffle null; SVG `controls=` floor; `_shouldLog` fix (raw `Area` vs Xenium `cell_area`).
5. Plots: `pl.spatialCooccurrence` default `value='logRatio'` with count-floor hatching and triangle on symmetric graphs;
   dot plot area scaling, natural order and a pitch/figsize argument on both renderers; violin with no log axis over log1p;
   `tl.umap` records its seed.
6. Later (D9): transformed-share parametric option in `tl.compareGroups`, chosen by n.

## C. Interface
1. **Words** from one lexicon (`server/lexicon.py` exists) covering every new noun, with a beginner word and a CDP check that
   no other spelling appears (UX-05/13/14). States: Done / Out of date / Needs fixing, each with cause and one action.
2. **Availability row:** blocked = reason + unlocking step; not-for-this-data folds at the foot (UX-10, UX-11).
3. **Guided flow** (OWNER-02/03): **first change is reverting the auto-next merged in b33532f9**, with a CDP check that a
   finished step stays on its result. Announced Next block under the result with a computed post-run check line ("Looks
   fine" / "Check this - 3 groups hold under 0.1% of cells") (BEGINNER-R2-05); next step opens inline, growing from the
   click. Cell types route cards (OWNER-REQ-01): Gate in the viewer (preferred, takes longer - only with an image), Gate on
   the data, Cluster; table-only projects show gating locked with the reason. Final card: 4-6 plain sentences (computed vs
   check), the replicate caveat, "Make a figure / Export report / Compare" (BEGINNER-13).
4. **Automatic cell types** (OWNER-REQ-02/03): **Match markers** pre-filled with the closest graph name per channel (owner:
   "pre-fill with closest match"), each shown as *suggested* until confirmed with one "Use these matches" button;
   ambiguous ones listed first; DNA/background channels get "not a marker". "x/N matched". Then a visual summary of
   identifiable types, clickable to the marker graph; alternative: custom cell types. Works on quality-filtered cells: the
   Subset file carries `.raw` and layers (or reads the parent), fixing BEGINNER-01/02 **[BEGINNER-R4-10]**. Per-marker gate
   status (set / threshold / who) with "check this gate" to the viewer (BEGINNER-22).
5. **Scatter component** (OWNER-REQ-04, D5): scimapEmbed generalised to any coordinate pair; WebGL, all cells; zoom/pan
   always; "Select cells" expands lasso/annotate with undo/redo tied to the Label cells draft; "Colour by" chip on the plot;
   image picker on the plot; um scale bar; y down; equal aspect; legend in its own column.
6. **Right sidebar** (D2): open by default; view cards replace the step's plot; never empty, never stacks; follows the step
   the user chose.
7. **How to read this:** opens as a panel beside the plot, never over it (PR-7) **[BEGINNER-R4-13]**; content from
   `guides/reading/<family>.yaml`, seeded from the biologist's 33 drafts; observed vs hypothesis pills; one generated
   interpretation line on the step.
8. **Messages:** errors and refusals live on the step and in Run all's list; toasts only confirm; dialogs trap and return
   focus; delete asks or offers lasting undo; segmented-field help rendered.
9. **Forms:** plain labels, Seed and method choices under More settings, illustrations, auto values say their source.
10. **Project switcher** on the project chip: Open project / Open dataset / Create dataset (BEGINNER-05).

## D. Quality and ST
- Check quality: per-image MAD thresholds via `pp.calculateQcThresholds(perSample=True)` plus an **image-level check** so a
  whole bad image is not hidden (COMPUTATIONAL-R2-01, COMP-R4-13); ST adds transcript count and control fraction;
  "Leave flagged out" chooses reasons and reports the share removed per cell type.
- Multi-image clustering: a disclosure that separates composition from batch ("clusters follow images" vs "images differ
  in composition"). **No integration offer** - it would erase patient and condition biology that Compare reads
  **[COMP-R4-14, rethink]**.
- Stability check on demand: seed agreement against a permuted-marker null (noise ARI ~0.2, gradients 0.57-0.81)
  (QA-DATA-01, COMP-R4-15).

## E. P0 -> change map
| P0 | Change |
|---|---|
| ARCHITECTURE-01 layer/graph reruns never outdate | A2 recorded reads + content stamps |
| ARCHITECTURE-02 shared working file | A4 copy by default, registry, fresh bridge id |
| ARCHITECTURE-03 reuse without checking | A3 stamp check on reuse and cache |
| ARCHITECTURE-04 Make current on old upstream | A2 derived state; A3 restorable check |
| BEGINNER-06 control probes as genes | A1 + B3 reader rule, controls to obsm |
| BIOLOGIST-02 um as px | A1 unit from the record, 3-30 um band |
| COMPUTATIONAL-01 interaction colour/null | A7 + B5 |
| COMPUTATIONAL-03 chosen markers ignored | A2 useGraph=False / own graphKey; recorded reads |
| INTERPRETATION-23 uns overwrite | A2 per-step keys `(file, data, slot, name)` |
| PRINCIPLES-02 input drift | A5 pinning + A2 producer-named reads |
| QA-DATA-10 CRC refused on QC column | A1 image column rule + data card |
| QA-STATE-01 rerun after failure | A2 derived state |
| QA-STATE-03 killed run half-written | A3 two-phase commit + reconcile |

## F. Build order (each step leaves the suite green)
1. **A0 lineage seam** (unchanged behaviour) + C3's auto-next revert.
2. **B** (SCIMAP Pro 1-5) on its branch, wheel into the env; Plexora guards each with `install.supports`.
3. A1 facts + data card; A2 graph with parity shim over `tools.availability`, then recorded reads and tokens inside the seam;
   A5 pinning; A11 fields.
4. A3 two-phase commit on the bridge; A4 working files and the D1 radios; A6 pseudo-steps; A10.
5. A7 results contract; A8 views resolver; A9a script export.
6. C1-C10 (C5 scatter, then A9b figure export), D.
7. Validation: tests per finding class (every round-4 attack names one), the 38 principle checks, CDP walks per modality,
   re-review.
Sizes (architect): A0 S, A1 M, A2 L, A3 M, A4 L, A5 M, A6 M, A7 M/L, A8 L, A9a S, A9b L, A10 S-M, A11 S, B L, C L, D M.
Riskiest seam: `adapter.execute` x spatialbridge workspace x `versions.save/restore`, where a run's writes meet the
file's identity.
