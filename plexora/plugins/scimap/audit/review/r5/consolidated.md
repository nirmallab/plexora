# Round 5 re-review: consolidated P0/P1 (2026-11-30)

Inputs: `r5/{beginner,qa,ux,power-user,computational,interpretation,architecture}.yaml`. `biologist.yaml` landed later;
its items are at the end, under "Biologist (added after)".

Collected: every new P0/P1, and every recheck of an earlier P0/P1 with status not_fixed, partly or regressed (none
regressed). P2/P3 appear only as folds where they share code with a collected item. Severity of a recheck is the
original one. "Confirmed" = the cited cause was read in code for this consolidation.

## Collected items

### New findings (5 P0, 24 P1)

| Id | Sev | Merged with | Status | Problem | WP |
|---|---|---|---|---|---|
| QA-R5-01 | P0 | ARCHITECTURE-R5-01 (P1); rechecks ARCHITECTURE-01, ARCHITECTURE-03 | new, confirmed (lineage.py:253-272 hashes `effective.inputs` only; notebooks.py:3062 `_reuse`) | Run on a step outdated by a graph/layer/outside change reuses the old result and stays outdated for good | WP21 |
| ARCHITECTURE-R5-02 | P1 | rechecks QA-STATE-01, ARCHITECTURE-R2-02 | new, confirmed (notebooks.py:2128 keeps `previous` only when it is done) | A second failed or cancelled rerun in a row drops the good result ("no result yet") | WP21 |
| QA-R5-07 | P1 | recheck ARCHITECTURE-R2-02 (QA: not_fixed) | new | A cancelled attempt clears the outdated mark; header shows the attempt's settings over the old result | WP21 |
| ARCHITECTURE-R5-06 | P0 | UX-R5-20 (P1); rechecks INTERPRETATION-23, ARCHITECTURE-R2-04 (interp) | new, confirmed (no client file reads `verified`/`not_verified`; notebooks.py:802 sets it on `derived` only) | Pre-rebuild notebooks show known-wrong results (cohort distance cell types x domain_*) as Done; token staleness off for them | WP22 |
| ARCHITECTURE-R5-03 | P1 | rechecks ARCHITECTURE-R2-04 (arch, QA), QA-STATE-10 | new | Keep as is on Cell composition keeps the old headline while new views draw the live column | WP22 |
| QA-R5-05 | P1 | ARCHITECTURE-R5-05 (P2) | new | A column rewritten outside Plexora is unseen until a run, then blamed on another notebook | WP22 |
| QA-R5-06 | P1 | recheck ARCHITECTURE-02 | new | Another notebook's Prepare empties obsm/obsp but PCA & neighbors stays Done | WP22 |
| QA-R5-02 | P0 | – | new, confirmed (phenostep.py:50-56 `_markers` keeps exact panel names only) | Cell-type rules silently drop markers not spelled as on the panel ("CD20+ Ki-67+" labels every B cell) | WP23 |
| QA-R5-10 | P1 | – | new; partly moot: the SCIMAP Pro worktree has since merged `hl.markerGraph.workflow` (0cf98f2); no version guard in Plexora | Cell Type Builder routes fail with AttributeError on an older SCIMAP Pro while install.probe says compatible | WP23 |
| QA-R5-03 | P0 | rechecks QA-R2-02 (arch, comp, QA); COMPUTATIONAL-R5-09 (P3) | new, confirmed (tools.py:1027 `useGraph: True`) | Clustering partitions the graph an adopted file brought (1227 clusters), chip says "On the PCA & neighbors graph" | WP24 |
| QA-R5-08 | P1 | recheck QA-DATA-01 (QA, interp) | new | Over-split clusterings (6 on one marker, 16 for 3 populations) presented as cell types with no warning | WP24 |
| INTERPRETATION-R5-02 | P1 | recheck QA-DATA-01 | new | Check stability fails on both demo datasets with a developer error (raw layer, sparse ST) | WP24 |
| COMPUTATIONAL-R5-01 | P0 | recheck COMPUTATIONAL-01 | new, confirmed (SCIMAP Pro spatialCooccurrence.py:664-666 keeps observed > 0; headlines.py:415-417 and results.py:501-502 floor the observed count) | Complete avoidance vanishes; the headline names a weaker pair as "least" | WP25 |
| INTERPRETATION-R5-01 | P1 | – | new | Distance and interaction headlines are led by 20-30-cell kinds with no count shown | WP25 (interaction), WP31 (distance) |
| INTERPRETATION-R5-04 | P1 | recheck INTERPRETATION-06 | new | Interaction rows in text order (0,1,10,...) while columns are natural; download a different shape | WP25 |
| COMPUTATIONAL-R5-03 | P1 | recheck COMPUTATIONAL-09 | new, confirmed (tools.py:1192, 1220 `_replicate(..., image)`) | Cross-image interaction test and region expression count images as replicates when a patient groups them | WP25, WP31 |
| BEGINNER-R5-01 | P1 | recheck BEGINNER-02 | new, confirmed (notebooks.py:2737 `column_summary` uses `work_of(document)`, the main file) | Steps on "Passed quality" draw views, Color by and Name groups from the parent file | WP26 |
| UX-R5-04 | P1 | recheck BEGINNER-03; QA-R5-12 (P2) | new | Leave-out bar reads as already applied; later steps silently include flagged cells | WP26 |
| UX-R5-01 | P1 | BEGINNER-R5-03, POWER-USER-R5-07, UX-R5-02 (P2); recheck BEGINNER-04 | new, confirmed (workflow.py:48 RESOLVED includes "blocked"; :356 counts it done) | Guided progress counts blocked steps as done: "6 of 8" after Prepare, then falls to "4 of 8" | WP27 |
| QA-R5-04 | P1 | QA-R5-15 (P2) | new, confirmed (notebooks.py:1306 no writer for a reuse write; :1580-1584 `_keep_both` falls through) | No Overwrite/Keep both question when the other notebook's write was a reuse; Keep both overwrites | WP28 |
| UX-R5-11 | P1 | UX-R5-09 (P2); BEGINNER-R5-14, POWER-USER-R5-09 (P3) | new | "Use the same data" leads to a refused Prepare; the setup sheet spins forever | WP28 |
| QA-R5-09 | P1 | – | new | NaN in X: message tells a no-code user to call sm.pp.flagInvalid; missing coordinates pass and crash distance | WP29 |
| INTERPRETATION-R5-03 | P1 | UX-R5-08 (P1); recheck BEGINNER-06 | new, confirmed (datacard.py:355-357 writes "no control probes" from the record only) | An earlier-prepared Xenium notebook keeps control probes in every view while the card says "no control probes" | WP29 |
| UX-R5-08 | P1 | = INTERPRETATION-R5-03 | new | same | WP29 |
| BEGINNER-R5-02 | P1 | recheck BIOLOGIST-02 | new | Radius field says "14 px · 3.0 µm" on µm data while the hint and the run use 14 µm | WP29 |
| COMPUTATIONAL-R5-02 | P1 | – | new, confirmed (SCIMAP Pro compareGroups.py:405-408 pseudocount 0.5/cellsPerUnit) | A type absent from one arm is reported as "189x the share", interval 183x-209x | WP33 |
| UX-R5-20 | P1 | = ARCHITECTURE-R5-06 | new | Cohort's first Spatial distance draws cell types against domain_* as Done | WP22 |
| ARCHITECTURE-R5-01 | P1 | = QA-R5-01 | new | same | WP21 |
| QA-R5-11 | P1 | – | new, confirmed (working.py:282-287 deliberate in-place for a project's own .h5ad) | An opened project .h5ad is the working file in place; steps write into the user's file | owner decision |

### Rechecks still open (originals P0/P1)

| Id | Sev | Merged with | Status (by reviewer) | Problem left | WP |
|---|---|---|---|---|---|
| ARCHITECTURE-01 | P0 | QA-R5-01; POWER-USER-R5-08 (P2) | partly (arch, QA, power) | Reuse loop; outdating stops after one hop (subset, recluster) | WP21, WP22 |
| ARCHITECTURE-03 | P0 | QA-R5-01 | partly (arch), not_fixed (QA), cannot_check (power) | Reuse key ignores read tokens | WP21 |
| QA-STATE-01 | P0 | ARCHITECTURE-R5-02 | partly (arch) | Kept result one level deep only | WP21 |
| ARCHITECTURE-R2-02 | P1 | ARCHITECTURE-R5-02, QA-R5-07 | partly (arch), not_fixed (QA) | Failed/cancelled attempts and the shown result | WP21 |
| ARCHITECTURE-02 | P0 | QA-R5-06 | partly (QA) | obsm/obsp outputs not checked after another Prepare | WP22 |
| ARCHITECTURE-R2-04 | P1 | ARCHITECTURE-R5-03, ARCHITECTURE-R5-06, QA-R5-05 | partly (arch, interp, QA) | Views drawn from the live file under an older run | WP22 |
| INTERPRETATION-23 | P0 | ARCHITECTURE-R5-06, UX-R5-20 | partly (arch, interp), not_fixed (UX) | Legacy cohort distance step still Done | WP22 |
| QA-STATE-10 | P1 | ARCHITECTURE-R5-08 (P2) | partly (arch) | Summary steps named as producers of the column they read | WP22 |
| QA-DATA-07 | P1 | POWER-USER-R5-08 (P2) | partly (power) | One-hop outdating | WP22 |
| BEGINNER-02 | P1 | BEGINNER-R5-01 | not_fixed (beg), cannot_check (UX) | Name groups "no column leiden_r1" on a subset | WP26 |
| BEGINNER-03 | P1 | UX-R5-04, QA-R5-12 | partly (QA) | Steps after Check quality include flagged cells with no note | WP26 |
| BEGINNER-04 | P1 | UX-R5-01 | partly (UX) | Progress count wrong | WP27 |
| OWNER-03 | P1 | UX-R5-07, UX-R5-12 (P2) | partly (UX) | Next block off screen; gone after Leave flagged cells out | WP27 |
| UX-11 | P1 | – | partly (UX) | Custom start cards are the imaging three on every data kind (scimapWorkspace.js:1204-1206) | WP27 |
| BIOLOGIST-12 | P1 | UX-R5-16, BEGINNER-R5-05 (P2) | not_fixed (beg), partly (UX) | End card has no observations → hypotheses → next experiments; QC reading generic | WP27 |
| QA-R2-02 | P1 | QA-R5-03 | partly (arch, comp, QA) | Foreign graph partitioned | WP24 |
| QA-DATA-01 | P1 | QA-R5-08, INTERPRETATION-R5-02 | partly (QA), not_fixed (interp) | No over-clustering warning; stability check broken | WP24 |
| POWER-USER-R2-04 | P1 | – | not_fixed (power) | Advanced refuses useGraph "set by the form above" though no field exists | WP24 |
| COMPUTATIONAL-01 | P0 | COMPUTATIONAL-R5-01 | partly (comp) | Observed floor; never-observed pairs missing | WP25 |
| INTERPRETATION-06 | P1 | INTERPRETATION-R5-04, INTERPRETATION-R5-05 (P2) | partly (beg, interp, UX) | Interaction rows and distance export in text order | WP25, WP31 |
| COMPUTATIONAL-09 | P1 | COMPUTATIONAL-R5-03 | partly (comp, power) | Compare fixed; interaction and regions still default to image | WP25, WP31 |
| BIOLOGIST-05 | P1 | POWER-USER-R5-01 (P2) | partly (power) | Run record says unit "edge", n 1,419,728 | WP25 |
| BIOLOGIST-02 | P0 | BEGINNER-R5-02 | partly (beg, comp) | Radius form text keyed on the static "px" unit (scimapCells.js:527-532) | WP29 |
| BEGINNER-06 | P0 | INTERPRETATION-R5-03, UX-R5-08 | partly (interp, UX) | Legacy Xenium keeps controls; card says none | WP29 |
| QA-DATA-16 | P1 | – | not_fixed (comp) | Images in different units: one radius, one coordinate pair (WP04 left) | WP29 |
| INTERPRETATION-02 | P1 | INTERPRETATION-R5-13 (P2), BEGINNER-R5-13 (P3) | not_fixed (comp), partly (interp) | Top markers / top-N picker: z of means, no floor (results.py:173-176 confirmed); controls and DNA1 lead | WP30 |
| COMPUTATIONAL-15 | P1 | – | partly (comp) | Name groups summary heatmap reads X (raw counts on ST) | WP30 |
| INTERPRETATION-08 | P1 | INTERPRETATION-R5-17 (P3) | partly (interp, UX) | Heatmap page title and download still "Mean expression", "Categories" | WP30 |
| BEGINNER-09 | P1 | BEGINNER-R5-10, INTERPRETATION-R5-07 (P2) | partly (beg, comp, interp) | Distance default matrix is raw distance; no view of the against-chance ratio the headline quotes | WP31 |
| COMPUTATIONAL-07 | P1 | – | not_fixed (comp) | Region expression sums the log layer; regions of one image tested as independent (no pairing arg in roiPseudobulkDE, confirmed) | WP31 |
| BIOLOGIST-04 | P1 | QA-DATA-20, COMPUTATIONAL-R5-07 (P2) | partly (comp) | SVG and region tables print cell-level adjusted p | WP31 |
| QA-DATA-20 | P1 | BIOLOGIST-04 | partly (comp) | Region table p unlabelled | WP31 |
| BIOLOGIST-13 | P1 | BEGINNER-R5-09, COMPUTATIONAL-R5-08 (P2) | not_fixed (beg, comp, interp) | Neighborhoods raw shares only; near-identical domains read as distinct | WP32 |
| BIOLOGIST-14 | P1 | INTERPRETATION-R5-15 (P2) | not_fixed (comp) | SVG has no within-cell-type option (none in SCIMAP Pro's signature, confirmed) | WP32 |
| BIOLOGIST-08 | P1 | – | not_fixed (power) | No way to compare interaction or distance between conditions (`tl.compareGroups(what="result")` exists) | WP33 |
| PRINCIPLES-08 | P1 | – | not_fixed (interp) | Composition offers "grouped by spatialOutlier_size" | WP33 |
| PRINCIPLES-24 | P1 | UX-R5-19 (P2, owner item) | partly (beg, UX) | Composition by-sample defaults to "batch" | WP33 |
| ARCHITECTURE-13 | P1 | ARCHITECTURE-R5-09 (P2) | partly (arch, QA) | Export ignores the run's stored gate thresholds | WP34 |
| POWER-USER-R2-01 | P1 | ARCHITECTURE-R5-09 | not_fixed (power), partly (arch) | same | WP34 |
| QA-STATE-09 | P1 | – | partly (arch) | Bundle carries no Label cells; import reads summaries only | WP34 |
| QA-DATA-09 | P1 | ARCHITECTURE-R5-07 (P2) | partly (arch) | Figure requests pile up behind any long step | WP34 |
| BIOLOGIST-06 | P1 | – | partly (power) | Tool still named "Cell-cell interaction" | owner decision (D8) |
| COMPUTATIONAL-R2-02 | P1 | – | partly (comp), cannot_check (power) | No batch metric or integration offer | owner decision (WP17) |

P2/P3 folded in because they share code with a collected item (each named in its WP row): ARCHITECTURE-R5-04 (WP21);
ARCHITECTURE-R5-05, -08, POWER-USER-R5-08 (WP22); BEGINNER-R5-04 warning part (WP23); COMPUTATIONAL-R5-09,
POWER-USER-R5-04, QA-R5-13 (WP24); COMPUTATIONAL-R5-04, INTERPRETATION-R5-11, POWER-USER-R5-01, -02 (WP25); QA-R5-12
(WP26); UX-R5-02, -07, -12, -16, BEGINNER-R5-03, -05, POWER-USER-R5-07 (WP27); QA-R5-15, UX-R5-09, BEGINNER-R5-14,
POWER-USER-R5-09 (WP28); BEGINNER-R5-07 (WP29); INTERPRETATION-R5-08, -13, -17, UX-R5-18, BEGINNER-R5-13 (WP30);
INTERPRETATION-R5-05, -07, BEGINNER-R5-10, COMPUTATIONAL-R5-07 (WP31); BEGINNER-R5-09, COMPUTATIONAL-R5-08,
INTERPRETATION-R5-15 (WP32); BEGINNER-R5-06, POWER-USER-R5-06, QA-R5-17 (WP33); ARCHITECTURE-R5-07, -09 (WP34).

Not collected (cannot_check, no status to act on): INTERPRETATION-R2-01 (no dataset with 3 per arm), ARCHITECTURE-04,
ARCHITECTURE-07, ARCHITECTURE-R2-01, QA-DATA-21.

## Owner decisions (do not build)

| Item | Question | Recommendation |
|---|---|---|
| PR-5.3 (pending) | Darken the SCIMAP Pro palette for 3:1 contrast | Yes; do it together with INTERPRETATION-R5-06 (one colour per category across steps and downloads), since both change every figure. |
| PR-6.5 (pending) | Ask for the pixel size before distance steps | Ask only when an image's unit is unknown (px with no pixel size); WP29 meanwhile refuses mixed-unit spatial steps with a reason. |
| QA-R5-11 | A project's own .h5ad is the working file in place (working.py:282-287, chosen so the viewer reads the notebook's columns); steps write into the user's file | Copy by default (D1 spirit, "nothing writes into source files unless asked"); in place only as a named choice on the Prepare card ("Writes into adopted.h5ad"). |
| BIOLOGIST-06 | Rename "Cell-cell interaction" | Keep the name (D8); the intro and reading already say proximity is not signalling. |
| COMPUTATIONAL-R2-02 | Batch metric or integration for multi-image clustering | WP17 chose no integration offer; at most add `pp.batchMetrics` as one number in the "clusters follow images" note. |
| UX-R5-19 (P2, tied to PRINCIPLES-24) | Describe-only Compare below 3 per arm (mock-up M2 "Add anyway") vs the rule "keep Compare's replicate gate" | Build as M2: a describe-only step (shares per sample, no test, no p); the gate stays for tests. |
| UX-R5-06 (P2) | Right sidebar opens as an overlay with a scrim at 1100 px (D2: open by default) | Keep D2 at 1280 px and wider; start closed below it. |
| POWER-USER-R5-05 (P3) | D10 seedless UMAP: "much faster" not true at 60k cells | Keep D10; drop the speed wording unless a 1M-cell test shows it. |

## What each reviewer found fixed (round 5)

- Beginner (20 of 27 rechecks fixed): the tonsil guided walk runs end to end in about a minute; Guided/Custom chooser, quality flags and leave-out, plain headlines, "describes this image", How to read this, honest "cannot compare 1 vs 2", units, the interaction key and the auto-opening guide.
- QA (18 of 29): outdated after a failed attempt, failed and interrupted writes, two windows, edits while Plexora is down, concurrent Run, the D1 copy/same question, Overwrite vs Keep both on a fresh clash, delete and undo, the .scimap round trip, the exported script (counts identical), Compare's refusal at 2+1.
- UX (12 of 23): no modal over a result, Next block under each step, blocked tools name the unlocking step, view cards replace the plot, Top markers shows every cluster, headline + unit line + Observed/Hypothesis on every result, project chip, ST reuses the imaging UI.
- Power user (16 of 27): every repeated run used what the card says; exported scripts reproduce the notebook exactly (ARI 1.0, interaction values identical); reruns take seconds; honest refusals hold.
- Computational (13 of 27): exact rank tests with ties and stated min p, no bootstrap at n = 3, nested patients in Compare, no cell-level p in headlines, per-image MAD QC, seeds recorded, chosen-marker clustering no longer partitions the whole graph.
- Interpretation (14 of 25): interaction colours enrichment over chance with counts, unit lines, effect-first headlines, Xenium in µm, controls set aside on a fresh Prepare, honest dot sizes, the sidebar replaces the plot.
- Architecture (15 of 27): content stamps are the truth, derived staleness, two-phase writes with startup recovery (a kill -9 was put back), atomic enqueue, two tabs caught by revision, no silent file sharing, fast cohort pages.

## Biologist (added after)

Input: `r5/biologist.yaml` (tonsil_LSP1, Tonsil cohort, Xenium; instance 8865). Same collection rule as above. WP21-WP24
were already being built when it landed, so nothing is added to them: new work goes to WP25-WP35 as carry-overs or to
the new WP36 (plan.md, "Carry-overs: biologist round 5"). The cell-type engine (SCIMAP Pro `tl.autoPhenotype` rules,
spill resolution, "likely" fills, tissue pruning, FOXP3/Treg calling) belongs to the custom-workflows session, whose
rule is that the automatic output stays unchanged without the owner's say: rule changes there are owner decisions below,
and the notebook only shows what the labels rest on.

### New findings (2 P0, 4 P1)

| Id | Sev | Merged with | Status | Problem | WP |
|---|---|---|---|---|---|
| BIOLOGIST-R5-01 | P0 | – | new (numbers observed, mechanism inferred) | 37% of cells labelled by the spill/neighbour rungs; spatial steps then report T-cell self-avoidance (CD8 T log2 -1.05 vs -0.26 by gates) as biology, with no note | WP36 (disclosure + leave-out); rung default: owner decision |
| BIOLOGIST-R5-02 | P0 | BIOLOGIST-R5-10 (P3) | new | `uns.celltypes_report` warnings (FOXP3 read as unmeasured, 40,698 conflicted, 11.4% named with a negative parent) never reach the page; a clean FOXP3+CD4+ cluster gets no Treg | WP36 ("Check these" list); Treg call: owner decision |
| BIOLOGIST-R5-04 | P1 | recheck BIOLOGIST-R2-01 | new (scimapCells.js:273 `checked: true` for every reason) | Leave flagged cells out ticks Isolated and Crowded by default: drops 16% of T cells vs 6% of Epithelial, no per-type view | WP26 also |
| BIOLOGIST-R5-06 | P1 | – | new | Xenium: 5 of 22 clusters are one tumour population split by a 1-count gene (MTRNR2L11); Find markers names it as 5 groups' identity | WP30 also (one gene tops many groups), WP32 also (near-duplicate clusters) |
| BIOLOGIST-R5-08 | P1 | – | new | SMA-only cells become "Fibroblast (likely)"; "Smooth muscle cell" collects SMA+ leukocytes; CD68-only/CD163-only become "Macrophage (likely)" | owner decision (engine rule); made visible by WP36's list |
| BIOLOGIST-R5-09 | P1 | – | new | Tonsil gets 3.5% "Myoepithelial cell (likely)" from PANCK+SMA+; setting Tissue = Tonsil changes nothing | owner decision (engine rule); made visible by WP36's list |

### Rechecks still open (originals P0/P1)

| Id | Sev | Merged with | Status (biologist) | Problem left | WP |
|---|---|---|---|---|---|
| BEGINNER-09 | P1 | BIOLOGIST-R5-03 (P2) | partly | Drawn matrix is raw distance; drawer says "no chance comparison" | WP31 (already: against-chance default view, reading matches headline); WP31 also folds R5-03 |
| BIOLOGIST-13 | P1 | – | not_fixed | Neighborhoods raw shares; domain_0/1 r=0.99 and 3/5 r=0.98 read as distinct | WP32 (already) |
| BIOLOGIST-10 | P1 | – | not_fixed | No cells per mm² in Cell composition | WP33 also |
| BIOLOGIST-R2-01 | P1 | BIOLOGIST-R5-04 | partly | Leave-out per reason, but all ticked; no flagged-by-type view | WP26 also |
| BIOLOGIST-14 | P1 | – | partly | SVG has no within-cell-type option; table shows z/adjusted p | WP32 (within type, already), WP31 (table headers, already) |
| BIOLOGIST-09 | P1 | – | partly | `celltypes_state` computed but no step reads it; no per-image "% of type X positive for Y" | WP33 also (state columns), WP30 also (per-image table) |
| BIOLOGIST-12 | P1 | BIOLOGIST-R5-12 (P2) | partly | No observations → hypotheses → next experiments; Cell types by region has no hypothesis line | WP27 (already: end card); WP31 also folds R5-12 |
| BIOLOGIST-08 | P1 | – | not_fixed | Compare fixed to proportion | WP33 (already: `what="result"`) |
| BIOLOGIST-17 | P1 | – | not_fixed | "Expression between regions - Not for this data" on imaging with regions | WP31 also |
| INTERPRETATION-03 | P1 | BIOLOGIST-R5-05 (P2) | not_fixed | Dot plot size legend does not match the dots; x labels overprint | WP30 also |
| DEFENDER-R2-01 | P1 | – | not_fixed (tools.py:1197-1200 `cellType = _latest(plain, document)`) | Expression between regions "within each cell type" uses the latest labels with no field | WP31 also |
| PRINCIPLES-07 | P1 | BIOLOGIST-R5-13 (P2) | partly | Faint-nucleus check skipped with "no nuclear stain" although Prepare kept DNA1 as a stain | WP29 also |

Fixed by the biologist's recheck: COMPUTATIONAL-01, BIOLOGIST-06 (name kept, D8), INTERPRETATION-23, COMPUTATIONAL-R2-01,
BIOLOGIST-02, BEGINNER-06, BIOLOGIST-15, BIOLOGIST-05, BIOLOGIST-03, BIOLOGIST-04, QA-DATA-20, UX-16, INTERPRETATION-07,
COMPUTATIONAL-09, PRINCIPLES-24 (other reviewers still list some of these as partly; their rows above stand).

P2/P3 folded: BIOLOGIST-R5-03, -12 (WP31); BIOLOGIST-R5-05 (WP30); BIOLOGIST-R5-10 (WP36, headline wording only);
BIOLOGIST-R5-11 (WP33); BIOLOGIST-R5-13 (WP29). BIOLOGIST-R5-07 (headline led by a 25-cell cluster) is already covered
by WP25's size floor (50 cells and 0.5% per image); nothing added.

### Owner decisions (biologist round 5, pending; do not build)

| Item | Question | Recommendation |
|---|---|---|
| BIOLOGIST-R5-01 | Should labels that feed spatial steps use the spill/neighbour rungs (today's default) | Keep the default; WP36 discloses the share and offers to leave those cells out. If the owner wants more, add a named second run "for spatial analysis: expression only" after the custom-workflows bench shows its identity cost, not a changed default. |
| BIOLOGIST-R5-02 | FOXP3 read as unmeasured, so no Treg despite a clean FOXP3+CD4+ cluster | Check the FOXP3 gate first (FOXP3+ in 28% of epithelial cells says it sits in the background); change the engine only if a correct gate still drops Treg, with an acceptance case FOXP3+CD4+CD3+ → Treg. |
| BIOLOGIST-R5-08 | A cell whose positive set equals a node's defining markers gets that node before any "likely" fill | Approve, with the acceptance cases SMA-only → Smooth muscle cell and SMA+CD20+ → B cell or conflict, after the lsp11385 bench shows no loss. |
| BIOLOGIST-R5-09 | Tissue context prunes types absent from the tissue; with no tissue, no "likely" type whose own markers are all absent | Approve both (tissue = Tonsil must remove Myoepithelial; unprunable cells stay "double positive"/Unknown); prefilling the tissue from the project name can follow in the notebook once the engine honours it. |
| BIOLOGIST-R5-10 (P3) | Fold types under ~10 cells into Unknown | No (a label change); WP36 names them in a "Rare calls" line instead. |
