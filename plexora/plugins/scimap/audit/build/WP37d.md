# WP37d: failed parents need signal (option a), D21 "(likely)" under a negative parent marker

Repos:
- SCIMAP Pro `scimappro-nbreview` (feature/notebook-graph): the engine change, its tests, CHANGELOG, registry.
- Plexora `plexora-nbreview` (feature/notebook-review): one version-guard test and the reports. No production change.
- biocognia-markers: not edited (`feature/broad-markers` at 80d789a, which also regenerated `docs/graph.html`, the
  item WP37c left).

Nothing is committed (this run's instruction). `audit/build/WP37d.diff` holds the SCIMAP Pro working tree against
WP37c's commit 2d71548, for plexora-2a.

## What changed

### (1) failedParents, option (a): built, and it passes all three checks
- A parent is still a candidate only where it is at most 1% positive in an image and at least half of its three or
  more judged children fail there.
- New: it is read as failed only where it **shows signal** in those children's positive cells.
  - The test: the parent's values in the cells positive for a failed child, against its values in the cells of the
    image positive for none of its children, as a Mann-Whitney AUC.
  - It must reach 0.75 (`FAILED_PARENT_AUC`, setting `parentSignalAuc`).
  - It is rank-based, so the rescaled values give what the linear ones would.
  - New reader `gatelocal.parentSignal`: it reads only the parent and its children, block by block, and only for
    candidates.
- Every candidate's test is recorded, fired or not, in `gate_check["parent_signal"]`: auc, cells, reference cells,
  both medians and the parent's share.
- With no reader (`signal=None`) nothing fires.
- The evidence stage moves to version 5.

| fixture | parent_signal AUC | fires | outcome |
|---|---|---|---|
| CD45 gate above a real stain (immune 0.40, rest 0.20, gate 0.5; 0.05% positive) | 0.995 | yes | CD45 suspect in img2; CD8 T, B and macrophage named (>90% each) |
| Dead CD45 (background everywhere in img2) | 0.498 | no | children suspect (CD3, CD4, CD8, CD20, CD68, CD163), as before D20 |
| plexora-2a `rare_immune.py` img2, tumour PanCK+ | 0.542 | no | 3 tumour cells immune, same as rule off |
| same, tumour with no panel marker | 0.526 | no | 17 tumour cells immune, same as rule off (15 "Macrophage (likely)") |

- Under WP37b's rule the `rare_immune` tumour cores named 204-328 tumour cells immune. Now the labels are identical,
  cell for cell, to a run with the rule off (pinned by a test).
- **"Gate near the 0.95 quantile":** at 5% positive, and also at 1%, the parent is not a candidate. The existing
  blame rule (round 6e) already handles that case:
  - with positives enriched in its children, CD45 is `blamed` and the children are not suspect;
  - the immune cells are named (probe: 250 of 250 per population).
  - The test uses a gate above the stain instead, the case only failedParents catches.
  - `parentMaxShare` stays at 1%.

### (2) D21: a direct match under a negative parent marker shows "(likely)"
- **The parent comes from the type tree, not from subset edges.**
  - Rule 1 records `parent_negative` on its decision: the own markers of the named type's ancestors when all of
    an ancestor's own markers read negative in the cell.
  - This is the same reading as the engine's `LINEAGE_INFERRED` and its "CD45 negative (lineage inferred)"
    rationale.
  - The row asked for subset edges. The installed graph has no subset edge from CD138 or CD56 to CD45: only CD3,
    CD20, CD68, CD163 and CD11c have one. So subset edges cannot give "Plasma cell (likely)".
  - No marker is named in `direct.py`'s code; a test parses its source to check this.
- **Only the label changes.**
  - The reason stays `LINEAGE_INFERRED` and the outcome stays `specific`.
  - The rationale reads "CD138+ → Plasma cell (likely); CD45 negative (lineage inferred)."
  - The record's per-type `likely` count follows the label. The `direct_match` rows carry `parent_negative`.
- **It is applied after the merge of stray labels and rule 2.**
  - Applied before the merge (my first version), it made "Plasma cell (likely)" a separate population on
    lsp11385, and the merge dissolved all 338 cells: 232 Epithelial, 65 "Immune" (a lineage fold despite CD45
    negative), 16 Smooth muscle and others.
  - Applied after, the merge judges these cells with their type's population, as in WP37c, and only the suffix
    changes.
- **The name stays plain:**
  - where the panel lacks the parent (nothing refutes the lineage);
  - where the gate check reads the parent as failed in that image (suspect, so unmeasured);
  - where the gate check **blames** the parent in that image (its gate too strict for its signal, so its negative
    reading says nothing). The blamed case is my reading of "not failed (per (1))", and it has a test;
  - for a type with no such parent: CD31 alone is Endothelial.
- D19 "(likely)" calls (`LIKELY_ALTERNATIVE_OPEN`) are unchanged.
- **Assignment version 8.** `hl.markerGraph.engine()` rules gain `parent_negative_likely`. Plexora's guard
  recomputes kept version-7 runs.
- **Invariant change.** The existing test `test_every_cell_has_one_outcome...` asserted that "(likely)" appears only
  on likely outcomes. It now allows D21's flagged cells (reason `LINEAGE_INFERRED`, `NO_CHILD_EVIDENCE` or
  `CHILDREN_UNMEASURED`) and requires a `parent_negative` row for them. The `_outcome` docs say so.

### (3) `direct.py` docstring
The long `direct_match.off` line is rewrapped, and the paragraph now describes D21.

### (4) Release notes
- The CHANGELOG "Requires biocognia-markers 0.2.6" line now says that `feature/broad-markers` (the `specific` field)
  must land on biocognia-markers main before 0.2.6 goes to PyPI, and 0.2.6 must be on PyPI before this release.
- `WP37.md` "Left" says the same. Its "Failed markers" section has a WP37d paragraph.
- The CHANGELOG D17 and D20 entries describe D21, the signal test, version 8 and evidence version 5.

### (5) Regression and accuracy (`<scratch>/bench37/`, rebuilt inputs; main e1f0ba6 unchanged, so WP37c's main runs reused)
**`tools/autoPhenotypeRegression.py`**, this tree against WP37c's `reg_c.pkl`. 16 of 18 cases are identical,
including `protein_failed_CD3` and `protein_failed_CD20`:
- `example` and `example_tonsil` each differ in 3 cells: CD56+ "NK cells" → "NK cells (likely)", with CD45
  negative (D21). The other differences are their rationale, the `parent_negative` record row and per_type NK likely
  17 → 20 (auto and replay arms).
- Against main, the differences are WP37c's list, the graph-version fields and these 3 cells. Those 3 cells are now
  "NK cells (likely)" as on main.

**Gate check on the real sets:**
- failedParents has no candidate anywhere (`parent_signal` empty) on lsp11385, PTCL (4 cores) and all 36
  simulated runs, so (1) moves no cell there.
- PTCL `core9` has CD3 blamed, as before. It holds no D21 cell.

**Main → WP37d accuracy (`accuracy.py`, " (likely)" stripped):**
- lsp11385 43.249% → 43.280%, PTCL 77.608% → 77.780%, sim 93.437% → 93.768%.
- Per type, these are identical to WP37c, so no type loses on lsp or PTCL; the WP37c table applies unchanged.

**WP37c → WP37d, every changed cell explained (all suffix-only, D21):**
- lsp11385, 349 cells:
  - 338 CD138 alone: "Plasma cell" → "Plasma cell (likely)", all 338, as expected; CD45 works there and is
    negative in all of them (WP37c);
  - 11 CD68 alone: "Macrophage" → "Macrophage (likely)". This also settles WP37c's open item: lsp's CD68-alone
    cells now read "(likely)".
- PTCL: 0 cells.
- sim, 38 cells: CD56 alone "NK cells" → "NK cells (likely)". By scenario:
  - `cd45_gate_high` 23;
  - `overlap_cd4` 11;
  - `tumour_abundant` 2;
  - `aberrant_tumour_cd45` 1;
  - `cd3_downregulated` 1.
- The other 373 CD56-alone cells are in `cd45_missing`. With no CD45 on the panel they stay plain (D20).

**Other single-marker counts:**
- sim CD31 alone: 15,736, all plain Endothelial (no parent marker above it).
- sim CD68 alone: 7, "Macrophage (likely)" (D19).
- Tonsil: not rerun. Its input (`review/inst/.../Tonsil_cohort.h5ad`) is no longer in the scratchpad.
  - In WP37's tonsil run (engine version 6), 215 CD68-alone cells were plain "Macrophage", all with CD45 negative in
    the rationale.
  - **Interpretation, not computed:** under WP37d they read "Macrophage (likely)", by D19 or D21.

## Tests
**SCIMAP Pro.** Every name cites BIOLOGIST-R5-08. Run with `PYTHONPATH=<scimappro-nbreview>:<biocognia-markers>/src:tests`
and the scimappro venv.

`test_autophenotype_failed_markers.py`:
- `..._wp37d_a_gate_above_a_real_cd45_reads_as_unmeasured_not_its_children`;
- `..._wp37d_a_dead_cd45_keeps_the_children_suspect`;
- `..._wp37d_a_rare_working_cd45_in_a_tumour_core_is_not_failed`, both tumour variants. It checks:
  - no `failed_parent`;
  - an AUC below 0.75;
  - labels identical to the run with the rule off.
- `..._d20_before_the_fix...`: now on the gate-above-stain fixture.
- `..._d20_failed_parents_rule`: with signal stubs (0.52 / none / 0.97), and the reader's arguments.

`test_autophenotype_direct_match.py`:
- `..._d21_a_direct_match_under_a_negative_parent_marker_reads_likely`: CD138 alone, CD56 alone, plain CD45+
  CD138+, plain SMA, the rationale, the record and the per-type count;
- `..._d21_an_unmeasured_parent_leaves_the_name_plain` (with CD31 alone as Endothelial);
- `..._d21_a_failed_parent_leaves_the_name_plain`;
- `..._d21_a_parent_the_gate_check_blames_leaves_the_name_plain`;
- `..._d21_direct_py_names_no_marker`;
- the engine-version tests now expect "8".

`test_tl_autoPhenotype.py`: the outcome invariant, as above.

The 13 files WP37c ran: **2442 passed** (WP37c: 2434). `registry.json` was rebuilt: one docstring line.

**Plexora** (`tests/test_wp37_direct_match.py`):
- `..._wp37d_a_cell_types_run_from_the_wp37c_rules_is_computed_again`.
- Full `plexora/plugins/scimap/tests`: **823 passed, 1 skipped, 1 xfailed** (WP37c: 822).

## Live check
- No client change, so `VERSION` is unchanged and there was no browser check.
- The engine ran on real data instead: lsp11385, PTCL, the 36 simulated runs and the regression tool.
- Scripts are in `bench37/`: `bench_d.py`, `runall_d.sh`, `gc_*_d.json`, `acc_d_*.txt`, `reg_d.pkl`, `reg_d_vs_c.txt`,
  `reg_d_vs_main.txt`. The fixture probes are in `wp37d/`.

## Left
- **For plexora-2a:** D21 is label-only. The outcome stays `specific` and the reason `LINEAGE_INFERRED`, so the
  report's "x% as the likely type" sentence does not count these cells. A proper likely reason (for example
  `LIKELY_PARENT_NEGATIVE`) would need a biocognia-markers change; I did not make one.
- **For plexora-2a:** the parent is read from the type tree (ancestor own markers), not from subset edges, because
  the graph has no CD138→CD45 or CD56→CD45 edge.
- **For plexora-2a:** a parent the gate check *blames* also leaves the name plain. I added this beyond the row's
  "failed (per (1))".
- **Observation (engine, not changed):** when the merge folds a stray label to its lineage, it names the lineage even
  where the lineage's own marker reads negative. In the pre-merge variant this produced 65 CD45-negative "Immune"
  cells.
- The "gate near the 0.95 quantile" case is handled by the existing blame rule, not by failedParents (see (1)).
- The sim `cd45_gate_high` scenario: 23 CD56-alone cells read "(likely)". The gate check flags no CD45 failure there
  (more than 1% positive, not blamed).
- Tonsil not rerun (input gone).
- Nothing committed, pushed or merged. Release order: biocognia-markers `feature/broad-markers` → main → 0.2.6 on
  PyPI → scimappro 0.1.35.
