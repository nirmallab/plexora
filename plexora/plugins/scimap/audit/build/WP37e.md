# WP37e: D22, "(likely)" on every call under a working, negative parent marker

Repos:
- SCIMAP Pro `scimappro-nbreview` (feature/notebook-graph): the engine change, `hl.markerGraph.checks`, tests,
  CHANGELOG, registry.
- Plexora `plexora-nbreview` (feature/notebook-review): the "Check these" line, the reading guide, tests.
- biocognia-markers: not edited. What a proper reason code needs is under "biocognia-markers needed".

Nothing is committed (this run's instruction). `audit/build/WP37e.diff` holds both working trees since WP37d
(SCIMAP Pro against d93be60, Plexora against HEAD), for plexora-2a.

## What changed

### SCIMAP Pro: one key for every call (`direct.parentLikely`)
- WP37d read the parent from the type tree for rule-1 decisions only. That lookup is gone.
- A cell's label now shows "(likely)" when all of these hold:
  - the decision flagged it `LINEAGE_INFERRED` (`_final` where `burden[k] > 0`, `_choose` where its lineage
    carries a burden);
  - its outcome is `specific` or `lineage` (a likely call shows "(likely)" already);
  - it has a type, and no later step set its label (`AFTER_DECISION`: merged, folded, a written requirement).
    Such cells keep their first decision's flag, which says nothing of their new label.
- **Applied after the merge of stray labels**, as WP37d placed it. `fold_strays` and the stray merging see the
  same labels as before, so only `result["shown"]` changes.
- **WP37d's plain cases are kept:**
  - parent off the panel, or read as failed (suspect): no burden, so no flag;
  - parent **blamed** by the gate check in that image: excluded per image, as in WP37d. The blamed markers now
    include the type's own markers (`negativeParents(..., own=True)`), so "Immune" named with its own CD45
    negative stays plain where CD45 is blamed.
    - The tonsil live run found this case. Before the fix, 353 "Immune (likely)" cells appeared with CD45 blamed.
- **Only the label changes.**
  - The reason, outcome, confidence, lineage, competing types, references and ladder are the decision's. No new
    reason is used, so `_CLEAN` and the reference populations are untouched.
  - The rationale shows the suffix, for example "CD3+ CD8+ → CD8 T cell (likely); CD45 negative (lineage
    inferred)."
  - The record's per-type `likely` count follows the label.
- **New record key `parent_negative_likely`:** `{cells, per_type: {"CD8 T cell (likely)": n, ...}}`, present only
  when there are any.
- **Report sentence:** "x% were named although a parent marker is negative, labelled '(likely)' (lineage
  inferred, lower confidence): check that marker's gate." The old flag-count sentence remains for results without
  the key.
- **`hl.markerGraph.checks` gains two lists.** Both are counted on the cells `data` holds, so a subset counts its
  own.
  - `parentNegativeTypes`: per label, with `label`, `type`, `name`, `cells` and the negative parent `markers`.
  - `parentNegativeMarkers`: per marker, with `marker`, `id`, `channels` and `cells`.
  - A cell's negative markers come from the provenance's `implied` levels, plus the type's own markers when none
    of them decided it.
  - `parentNegative` (the flag count) is unchanged, for compatibility.
- **Assignment version 9**, with docstrings in `autoPhenotype`, `markerGraph.engine` and `direct.py`.
  - Plexora recomputes kept version-8 runs through the existing engine facet.
  - A CHANGELOG entry was added, and `registry.json` was rebuilt (one docstring).

### Plexora
- **`labelbasis.parent_negative_line`** writes one summed line, for example: "Named although CD45 reads
  negative, so labelled (likely): Plasma cell 338, CD8 T cell 120, NK cells 3 and 2 more types (470 cells,
  0.8%)."
  - It names the three largest types and counts the rest.
  - Its length does not grow with the number of types: under 160 characters with 40 types.
  - With one marker, it links "Open the CD45 gate" (the channel). With several markers it reads "CD45 or CD3"
    and links no gate.
- **Fallbacks.** When no call took the suffix but cells are flagged, the WP36 count line stays: the gate check
  blames that marker (the tonsil), or SCIMAP Pro is older.
- **`SUMMARY_VERSION`** is now 14.
- **Reading guide** (`groups.yaml`): "(likely)" may also mean "its parent marker (CD45 for immune types) reads
  negative".
- **No client change**, so there was no `VERSION` bump.

### plexora-2a's checks
**(1) Only suffixes change.** These are the bench37 inputs with the SCIMAP Pro worktree. The files are
`bench_e.py`, `runall_e.sh` and `cmp_e.py` → `run/cmp_e.txt`.

WP37e against WP37d, with " (likely)" stripped:

| set | cells | label changes | reason changes | suffix changes |
|---|---|---|---|---|
| lsp11385 | 202,049 | 0 | 0 | 7,791 |
| PTCL (4 cores) | 15,108 | 0 | 0 | 217 |
| sim (36 runs) | 276,048 | 0 | n/a (WP37d kept no reason) | 2,752 |

- Every changed cell is flagged `LINEAGE_INFERRED` and now ends in " (likely)".
- Flagged cells left plain: merged cells only (lsp 1, PTCL 12, sim 4).
- Accuracy is therefore the WP37d table (lsp 43.280%, PTCL 77.780%, sim 93.768%), as the measure strips " (likely)".

The suffix changes by label and reason (WP37d → WP37e):
- **lsp:**
  - Macrophage 2,934 (LINEAGE_INFERRED);
  - Immune 2,341 and Dendritic cells 1,674 (CANNOT_CHOOSE);
  - CD8 T cell 581, Treg 185 and Plasma cell 20 (LINEAGE_INFERRED);
  - CD4 T cell 47 and T cell 9 (NO_CHILD_EVIDENCE).
- **PTCL:**
  - CD8 T cell 160 and Macrophage 28 (LINEAGE_INFERRED);
  - T cell 18, CD4 T cell 2 and Myeloid 1 (NO_CHILD_EVIDENCE);
  - Immune 8 (CANNOT_CHOOSE).
- **sim:**
  - CD8 T cell 1,505, Macrophage 391, Treg 306 and B cell 205 (LINEAGE_INFERRED);
  - CD4 T cell 303 (175 NO_CHILD_EVIDENCE, 128 LINEAGE_INFERRED);
  - Immune 21 (CANNOT_CHOOSE);
  - T cell 19 (NO_CHILD_EVIDENCE);
  - B cell 2 (RESOLVED_CREDIBILITY, a credibility winner with a burden).

**Against main (full scope):**

| set | label changes | suffix only | other |
|---|---|---|---|
| lsp | 10,889 | 10,418 | 471 |
| PTCL | 291 | 254 | 37 |
| sim | 23,730 | 22,599 | 1,131 |

- The "other" cells are WP37-WP37d's D17 moves, unchanged.
- Suffix-only cells include D17's "Smooth muscle cell (likely)" → plain (lsp 2,629, PTCL 38, sim 19,475).
- They also include D20's sim "NK cells (likely)" → plain (373, `cd45_missing`). The rest are D22 additions.

**Regression tool** (`tools/autoPhenotypeRegression.py`, `reg_e.pkl` against `reg_d.pkl`, ignoring `.timings`
and `.graph.package`):
- Every one of the 18 cases differs, but only in these fields: the label, the rationale, the record's per-type
  `likely`, the new `parent_negative_likely`, and the report record (its sentence).
- No reason, outcome, confidence, provenance or obsm column differs.
- The 4,004 label differences over the 36 arms are all suffix-only (`reg_strip.py`).

**(2) LINEAGE_INFERRED as a reason or flag, everywhere.** The reason does not change, so every consumer that reads
the reason or the flag still works:
- **SCIMAP Pro:**
  - `infer.summary`: now says the cells are labelled likely.
  - `markerGraph.checks.parentNegative`: the flag count, kept, plus the new lists.
  - `markerGraph.engine` rules: `parent_negative_likely`.
  - The `direct_match` rows' `parent_negative`: kept, for rule 1.
- **The invariant test** `test_every_cell_has_one_outcome...` now requires that every shown "(likely)" on a
  non-likely outcome has the flag, is never a merged or folded label, and is counted in `parent_negative_likely`.
- **biocognia-markers** reads the reason in `rationale` (via the flag, so the "CD45 negative (lineage inferred)"
  note stays), `CAP`, `_CLEAN`, `_requirements` (l. 396), `_spillParents`/`_routes` (the decision's flag) and the
  flag report (l. 1674). None changes under a suffix-only rule.
- **Plexora:**
  - `labelbasis` (Check these): new line, old line as the fallback.
  - The guide: updated.
  - No headline reads the reason.

**(3) The Check these line, live (CDP, instance `wp37e` on :8837, worktree SCIMAP Pro, tonsil_LSP1, Cell types
Automatic, 16 s).**
- **1440 px, before the blamed-own fix:** the line read "Named although CD45 reads negative, so labelled
  (likely): Macrophage 1,363, Immune 353 (1,716 cells, 2.9%)." with "Open the CD45 gate". It took two lines, under
  the conflicts line, and did not read as a wall. Shot: `review/shots/wp37e-1440/00-before-blame-fix.png`.
- **That run exposed two errors**, both fixed:
  - the "Macrophage 1,363" cells were `LIKELY_BY_PROPORTION`/`ALTERNATIVE_OPEN` calls (likely already), and the
    line counted them;
  - CD45 is blamed in every tonsil image, so "Immune" should have stayed plain.
- **After the fix:** the tonsil shows no D22 line, which is right, because the gate check blames CD45 there. The
  6,905 flagged cells are plain, and the WP36 count line "named although a parent marker is negative: check that
  marker's gate" stays. Shot: `review/shots/wp37e-1440/01-celltypes-check.png`.
- No console errors.
- tonsil_LSP2 and LSP3 gave the same result: CD45 is blamed there too.
- **Setup note:** the demo's tonsil `channelFile` pointed at a deleted `/tmp/image.ome.tif`. Only in this
  instance's copy, I pointed it at a two-channel stub (DNA1, CD3) in `inst/wp37e/`.

## Tests
**SCIMAP Pro** (`tests/test_autophenotype_direct_match.py`, every name cites BIOLOGIST-R5-08):
- `..._d22_cd8_t_cell_with_a_working_negative_cd45_reads_likely`. It covers CD3+ CD8+ CD45- → "CD8 T cell
  (likely)" (reason LINEAGE_INFERRED, outcome specific) and CD3 alone → "T cell (likely)". CD45+ CD8 T, SMA alone
  and CD31 alone stay plain, and D21's CD138 and CD56 keep theirs.
- `..._d22_the_record_report_and_checks_count_the_likely_cells_by_type`: the record, the report sentence,
  `checks` per type with CD45, and a subset.
- `..._d22_only_suffixes_change`: the same run with `parentLikely` naming no cell. Stripped labels, reasons,
  outcomes, lineage, competing types, confidence, `reference_cells`, counts and `folded` are identical, and every
  differing cell is flagged.
- `..._d22_an_unmeasured_failed_or_blamed_parent_leaves_the_name_plain`: CD45 off the panel, failed in img1 and
  blamed in img1.
- `..._d22_a_label_set_after_the_decision_keeps_its_own_suffix`: merged, folded, requirement, conflict and likely
  calls.
- `..._d22_a_lineage_named_with_its_own_blamed_marker_negative_stays_plain`.
- WP37d's D21 tests pass unchanged. The engine-version tests now expect "9".
- The `d22` module fixture isolates the lab overlay itself. A module fixture runs before the autouse `isolated`,
  and without this it read the real lab overlay; see Left.
- `test_tl_autoPhenotype.py`: the invariant, as above.
- **The 13 files WP37c/d ran: 2448 passed** (WP37d: 2442). An earlier run failed only on the stale
  `registry.json`, which was then rebuilt.
- **Plexora, full `plexora/plugins/scimap/tests`: 829 passed, 1 skipped, 1 xfailed** (WP37d: 823).

**Plexora** (`tests/test_wp37e_parent_likely.py`, every name cites BIOLOGIST-R5-08, wp37e):
- the line summed by type, with its length bound and the gate link;
- several markers;
- the count-line fallback;
- the example image end to end through `results.summarize`;
- a version-8 run computed again;
- the guide.

The WP36 test reads the new line when SCIMAP Pro gives `parentNegativeTypes`. The WP37d version test accepts
version 8 or higher.

## biocognia-markers needed (not made; for the lead on `feature/broad-markers`)
**What is needed.** A reason of its own, so that the outcome counts and the report's "x% as the likely type" include
these cells:
1. `inference.py` `REASONS`: append after `"NO_DEFINITION_MET"`, so that no code moves:
   `"LIKELY_PARENT_NEGATIVE",  # named by its own markers; a working parent marker reads negative (owner D22)`.
   `OUTCOME_OF`: add `"LIKELY_PARENT_NEGATIVE": "likely"`.
2. `Inference.__init__` l. 280: `reasonNames` must hold code 29 on runs without written requirements, for example
   `self.reasonNames = REASONS if self.strict is not None or <parent reason used> else BASE_REASONS`. The simplest
   form is `REASONS` always, but that adds `REQUIREMENT_NOT_MET`/`NO_DEFINITION_MET` as unused categories to every
   automatic run's `_reason` column, which the regression tool will flag. Alternatively, SCIMAP Pro's `_write`
   can take `I.REASONS[:max(len(inf.reasonNames), reason.max() + 1)]`; that change is SCIMAP Pro's, and nothing
   is needed here.
3. **Leave alone:** `_CLEAN` (the new reason must stay out), `PLAIN_LIKELY` (it must show), and `CAP` (the reason
   is set after the confidence; see below).
4. `rationale`: no change is needed, since the flag note "CD45 negative (lineage inferred)" stays. Optionally,
   add `elif why == "LIKELY_PARENT_NEGATIVE": pass` beside `LIKELY_ALTERNATIVE_OPEN`, so the reason is listed.

**SCIMAP Pro's side, once that lands.** The reason is set after the merge, in `infer.assign`, where
`parent_likely` is computed:
- `reason[parent_likely & (reason == LINEAGE_INFERRED)] = LIKELY_PARENT_NEGATIVE` and outcome → likely.
- It is guarded by `"LIKELY_PARENT_NEGATIVE" in I.REASON`, so that an installed 0.2.6 without the reason keeps
  today's suffix-only behaviour.
- Lineage reasons (NO_CHILD_EVIDENCE, CHILDREN_UNMEASURED, CANNOT_CHOOSE) and RESOLVED_* keep their reason: their
  reason says more, and their flag still marks them.
- Because it is set after the decision, the references, ladder, confidence, merge and `_CLEAN` stay as they are,
  and labels are unchanged.
- **The one visible change:** "specific" counts move to "likely" (for example lsp about 4,070 LINEAGE_INFERRED
  cells: 3,720 added here plus WP37d's 349).

The version can stay at 0.2.6 (unreleased), as for `specific`.

## Left
- **No live shot of the line with many types on real data.**
  - The demo's only CD45 data (the tonsils) has CD45 blamed in every image, so after the fix it correctly shows
    no line there.
  - The many-type form is pinned by the unit test (bounded length) and seen on lsp11385 in the bench
    (7,791 cells over 8 labels).
  - lsp11385 is not a project in the review demo.
- **The biocognia-markers reason** (above): this needs the lead. Until it lands, the D22 cells keep outcome
  `specific`/`lineage` in the counts.
- **Ladder winners settled on later rungs** (RESOLVED_SPILL and so on) never get the flag from the engine, even
  when burdened. They stay plain under this key (plexora-2a's choice). Only rung-0 credibility winners carry it
  (sim: 2 cells).
- **Pre-existing test leak:** the `ran` module fixture in `test_autophenotype_direct_match.py` reads the real lab
  overlay, because module fixtures run before the autouse `isolated`. Not changed here; `d22` isolates itself.
- **`checks.parentNegative` still counts flags that merged cells kept from their first decision.** It is kept for
  compatibility; the new lists exclude those cells.
- **Merged cells.** A cell merged into a population gets that population's label as it was before D22 (plain). A
  "CD8 T cell (likely)" population can therefore hold a few plain "CD8 T cell" cells that merged into it (lsp 1,
  PTCL 12, sim 4 flagged; the merge also moves unflagged cells).
- The `wp37e` instance was stopped. Nothing was committed, pushed or merged.
