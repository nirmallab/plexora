# WP37f: SCIMAP Pro side of the LIKELY_PARENT_NEGATIVE reason (owner D22)

Repos:
- SCIMAP Pro `scimappro-nbreview` (feature/notebook-graph): the reason, the reason categories, `checks`, version
  10, tests, CHANGELOG, `registry.json`.
- Plexora `plexora-nbreview` (feature/notebook-review): tests only (no production change was needed; see below).
- biocognia-markers `feature/broad-markers` at 14250d0 (the lead's "Reason LIKELY_PARENT_NEGATIVE"): not edited.

Nothing is committed (this run's instruction), including `audit/build/WP37e.diff`, which the plan row asks to
commit: it stays untracked for the lead. `audit/build/WP37f.diff` holds both working trees against HEAD
(SCIMAP Pro 4baba30, Plexora ee967d02), for plexora-2a.

## What changed

### SCIMAP Pro
- **`direct.parentLikelyReason(result)`**, called in `infer.assign` right after `parentLikely` (after the merge of
  stray labels):
  - cells with `parent_likely` and reason `LINEAGE_INFERRED` get `LIKELY_PARENT_NEGATIVE` and outcome `likely`;
  - lineage reasons (NO_CHILD_EVIDENCE, CHILDREN_UNMEASURED, CANNOT_CHOOSE) and RESOLVED_* keep theirs;
  - guarded by `"LIKELY_PARENT_NEGATIVE" in I.REASON`: a biocognia-markers without it keeps WP37e's suffix only.
  - Set after the decision, so references, ladder, confidence, `_CLEAN` and labels are unchanged.
- **`direct.reasonNames(inf, reason)`**: `I.REASONS[:max(len(inf.reasonNames), reason.max() + 1)]`, used for
  `<label>_reason`'s categories and the record's `vocab["reason"]`. An automatic run with no moved cell keeps the
  27 base categories; one with moved cells gains the two written-requirement categories plus the new one (the
  code is 29).
- **`hl.markerGraph.checks`' `parentNegativeTypes`/`parentNegativeMarkers`** read outcome specific/lineage only;
  they now also take cells with reason `LIKELY_PARENT_NEGATIVE`. Without this, "Check these" would have lost every
  moved cell. `parentNegative` (the flag count) is unchanged: the flag stays.
- **Rationale:** no change. The flag note "CD45 negative (lineage inferred)" stays; the optional listing is
  biocognia-markers', not added.
- **Report:** the "x% as the likely type" share now includes these cells (from the outcome counts); the D22
  sentence (from `parent_negative_likely`) is unchanged.
- **Assignment version 10** (`autoPhenotype` STAGES), docstrings in `autoPhenotype`, `markerGraph.engine`,
  `direct.py`. CHANGELOG entry under the D22 one. `registry.json` rebuilt (one docstring).

### Plexora
- Grepped every reader: no headline, "Check these" line or count in Plexora reads `_outcome`, `_reason`'s
  LINEAGE_INFERRED or the outcome counts. "Check these" reads `checks` (fixed above) and the headline the label
  column (unchanged). So no production change.
- Kept runs recompute through the existing engine facet: version 10 changes a Cell types run's identity.
- The WP37e version test accepts 9 or higher.
- `SUMMARY_VERSION` not bumped: summaries are unchanged for the same labels, and the runs recompute anyway.

## Bench (bench37 inputs, `bench37/bench_f.py`, `runall_f.sh`, `cmp_f.py` → `run/cmp_f.txt`)

WP37f against WP37e:

| set | cells | label changes | reason changes (all LINEAGE_INFERRED → LIKELY_PARENT_NEGATIVE) |
|---|---|---|---|
| lsp11385 | 202,049 | 0 | 4,069 |
| PTCL (4 cores) | 15,108 | 0 | 188 |
| sim (36 runs) | 276,048 | 0 | 2,573 |

- Moved cells by label:
  - lsp: Macrophage 2,945, CD8 T cell 581, Plasma cell 358, Treg 185;
  - PTCL: CD8 T cell 160, Macrophage 28;
  - sim: CD8 T cell 1,505, Macrophage 391, Treg 306, B cell 205, CD4 T cell 128, NK cells 38.
- Every moved cell already read "(likely)". No `LINEAGE_INFERRED` reason is left in any set.
- Outcome counts, WP37e → WP37f:
  - lsp: specific 135,068 → 130,999, likely 30,226 → 34,295 (lineage 14,548, unknown 22,207 unchanged);
  - PTCL: specific 7,399 → 7,211, likely 4,617 → 4,805 (lineage 3,012, unknown 80 unchanged);
  - sim: specific 217,594, likely 17,817, lineage 39,770, unknown 867 (WP37e's sim run kept no outcome; the
    difference is the 2,573 moved cells).
- Accuracy is the WP37e/WP37d table, since labels are identical.

## Tests
**SCIMAP Pro** (`tests/test_autophenotype_direct_match.py`, every name cites BIOLOGIST-R5-08):
- `..._wp37f_cd3_cd8_cd45_negative_takes_the_reason_likely_parent_negative`: CD3+ CD8+ CD45- → "CD8 T cell
  (likely)", reason LIKELY_PARENT_NEGATIVE, outcome likely, rationale keeps "CD45 negative (lineage inferred)";
  CD3 alone keeps its lineage reason and outcome; categories = vocab; record reasons and counts.
- `..._wp37f_a_marker_graph_without_the_reason_keeps_the_suffix_only`: `I.REASON` without the key → identical
  labels, reason LINEAGE_INFERRED, outcome specific, categories = BASE_REASONS, same `checks` rows.
- `..._wp37f_only_lineage_inferred_calls_move_and_no_unused_category_is_added`: unit test of both helpers.
- Updated: D21's direct-match test and D22's first test expect the new reason; `..._d22_only_suffixes_change`
  now allows reason/outcome changes only on the moved cells and checks the counts; engine version "10".
- The 13 files WP37c-e ran: **2450 passed, 1 failed** (the stale `registry.json`), then rebuilt;
  `test_ai_registry.py` 31 passed. `test_autophenotype_direct_match.py` 34 passed.

**Plexora** (`tests/test_wp37f_parent_reason.py`, names cite BIOLOGIST-R5-08, wp37f):
- example image end to end: moved cells exist and read "(likely)"; the "Check these" line counts them
  (`parentNegativeTypes` sums to `parent_negative_likely`); the line, groups and headline equal those of a run
  with a biocognia-markers lacking the reason;
- a version-9 run is computed again.
- **Full `plexora/plugins/scimap/tests`: 831 passed, 1 skipped, 1 xfailed** (WP37e: 829).

## Live check
No client change, so no browser check: the label column, the headline and the "Check these" text are byte-identical
to WP37e (pinned by the end-to-end test above). WP37e's live shots stand.

## Left
- `audit/build/WP37e.diff` not committed (this run was told not to commit); the lead commits it with WP37f.
- The optional `rationale` listing for the reason belongs to biocognia-markers; not added.
- The report's "likely" sentence ("where the panel cannot rule out another") now also covers these cells; the D22
  sentence names them separately. No wording change made.
