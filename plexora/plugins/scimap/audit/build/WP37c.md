# WP37c: WP37b gaps (broad-marker field, stale graph, accuracy reruns)

Repos:
- SCIMAP Pro `scimappro-nbreview` (feature/notebook-graph): the engine change and its tests.
- Plexora `plexora-nbreview` (feature/notebook-review): the run identity, tests and reports.
- biocognia-markers: not edited. It is read from `../biocognia-markers` (branch `feature/broad-markers`, the lead's
  commit 4bc38e9).

Nothing is committed (this run's instruction). For plexora-2a, `audit/build/WP37c.diff` holds two diffs:
- the SCIMAP Pro working tree against WP37b's commit c69f3ff;
- the biocognia-markers commit 4bc38e9.

`registry.json` was rebuilt and did not change.

## What changed

### (1) The `specific` field, read from the real graph
- The xfail `test_biologist_r5_08_the_marker_graph_marks_vimentin_broad` now passes, with no xfail mark.
  - On the shipped graph (2026-11-30), `m:vim` has `specific: false`, and `judgesBreadth` is true.
- New test, on the shipped graph with no stub:
  - Vimentin alone: all 150 planted cells read "Fibroblast (likely)";
  - Vimentin+ FAP+: plain "Fibroblast";
  - Vimentin+ PDGFRA+: plain "Fibroblast".
- Regression tool against WP37b: `protein_stroma`'s one Vimentin-alone cell is "Fibroblast (likely)" again,
  identical to main. Nothing else changed except the graph version and digest fields.

### (2) Stale install: rule 1 off, never reading a missing field as "specific" (plexora-2a)
- `direct.judgesBreadth(graph)`: true when any marker in the graph carries `specific`.
  - It is false on an older graph (a 0.2.6 install from before 2026-11-30), and false when no graph loads.
- `direct.apply` (rule 1) changes nothing on such a graph.
- Inside rule 2 (`fibre`), the rule-1 call is skipped on such a graph. The cell keeps its pattern's own decision
  without the fibre markers. Rule 2 still runs: it does not depend on breadth.
- `infer.assign` logs one line, `direct.STALE`:
  "Direct match off: the marker graph <version> is too old (no marker says whether it can name a type alone);
  update biocognia-markers."
- The record gets `direct_match.off = "rule 1: marker graph too old"`. It is written even when nothing moved.
- `hl.markerGraph.engine()` now returns `"off": ["direct_match"]` on such a graph, and `[]` otherwise. The version
  stays "7".
- **Plexora:**
  - `install.engine_rules_off()` (cached) reads that field;
  - `notebooks._identity` adds an `engine_off` facet to automatic Cell types runs, only when the field is not
    empty.
  - So a result made with the rule off is computed again once biocognia-markers is updated. Every other identity
    is unchanged.
- Checked on real data with the graph stub stripped of the field (`bench37/bench_stale.py`):
  - lsp11385 differs from main in 132 cells and PTCL in 37, all of them rule 2;
  - rule 2 gives the same labels as this branch in every one of those cells (lsp 244, PTCL 30);
  - the only differences from this branch are the rule-1 cells (lsp 2,979, PTCL 38).
- CHANGELOG: the D17 entry now says that Vimentin with FAP or PDGFRA is a Fibroblast, and how the rule behaves on
  an older graph.

### (3) Accuracy reruns (scratchpad `bench37/`)
**Rebuild.** The inputs are copies, built in `bench37/` from session b3cc0559's transcript. Originals were only
read.
- `uq/sim.py`:
  - the Write, then 2 Edits;
  - then the 3 Bash python edits, in transcript order: LEVEL 0.35; cellsd 0.60 and overlap_cd4 0.9; the workflow
    relations.
- `bench/lsp11385_gated.h5ad`:
  - built by `stage1.py`;
  - the gates come from the Bash call's printed output (73 channels). I did not read the Plexora database under
    Application Support;
  - the h5ad original has moved to `~/Downloads/data/LSP11385_auto/lsp11385.h5ad` and was read there.
- `uq/ptcl/ptcl6.h5ad`:
  - built by `prep.py` with the transcript's later fix (core 4 and core 12 gate CSVs use `gate_start`);
  - it reads the OneDrive originals.
- **Proof the rebuild is faithful:** SCIMAP Pro main (e1f0ba6, unchanged) on the rebuilt inputs gives labels and
  rationales identical, cell for cell, to WP37's stored main runs:
  - lsp 202,049 cells;
  - PTCL 15,108 cells;
  - sim 276,048 cells.

**Main vs this branch** (automatic mode; `accuracy.py`, which strips " (likely)"):

| set | overall main → branch | per type that moves | cells changed (label) |
|---|---|---|---|
| lsp11385 (owner's tree, not independent) | 43.249% → 43.280% | CD4 T 75.71 → 75.84; CD8 T 96.99 → 97.07; DC 94.59 → 94.92; Immune 38.89 → 39.00; Macrophage 76.15 → 76.31; Stromal 68.49 → 68.51; Treg 90.30 → 90.43. Others unchanged; none loses | 3,111 (471 change type) |
| PTCL, 4 cores (lab labels, independent) | 77.608% → 77.780% | Immune cells 26.99 → 27.30; T cells 54.05 → 54.37; Tumor CD3- 51.96 → 52.45; Tumor CD30+ 87.98 → 88.02; Tumor CD4- CD8- 94.24 → 94.49; Tumor T cell marker negative 74.51 → 75.03; ASMA+ 93.94 → 93.94. None loses | 75 (37 change type) |
| sim, 18 scenarios × 2 seeds (truth) | 93.437% → 93.768% | Endothelial 86.76 → 92.12; Stromal 95.39 → 94.99 (−95, 68 in `heavy_spill`); NK 79.53 → 79.56; B cell, Tumour −0.01 | 21,017 (1,131 change type) |

- lsp and PTCL are **identical to WP37's "after" run**.
- sim differs from WP37 in 8 cells:
  - 7 CD68-alone cells: "Macrophage" → "Macrophage (likely)" (D19);
  - 1 CD31+ CD68+ cell (`cd45_missing`, truth Endothelial): it is main's "Macrophage (likely)" again. In WP37 it
    had been merged into Endothelial from a stray "Macrophage" label. This is the 0.001-point difference.

**Every changed cell explained** (main → branch):
- **lsp, 3,111 cells:**
  - 2,628 SMA alone, likely → plain (D17 rule 1);
  - 338 CD138 alone → Plasma cell (rule 1, D20);
  - 11 CD68 alone (see below);
  - 132 SMA+ cells with a CD45+ lineage, or SOX10/MART-1, moved by rule 2 (D17) to Plasma cell, DC, Immune,
    Melanocytic, Macrophage, CD4 T, CD8 T or Treg;
  - 2 merge knock-ons through the renamed "Smooth muscle cell" population: CD68+ SMA+ and CD138+ CD68+ SMA+.
- **PTCL, 75 cells:**
  - 38 SMA alone, likely → plain (rule 1);
  - 37 rule-2 cells: CD4 T 21, Follicular dendritic cell 9, T cell 3, CD8 T 2, Immune 1, Myeloid 1.
- **sim, 21,017 cells:**
  - 19,311 SMA alone (rule 1);
  - 1,014 CD31 alone → Endothelial (rule 1);
  - 411 CD56 alone → NK cells (rule 1, D20);
  - rule-2 SMA+ lineage cells to their lineage, or SOX10/MART-1 to Melanocytic;
  - the rest, 195 cells in all, are merge knock-ons. Their rationale says "merged from ..." in main or in the
    branch: once rule 1 makes NK cells, Endothelial or plain Smooth muscle a real population, a stray label is no
    longer merged, or merges into the renamed population. Examples:
    - CD56+ SMA+, CD3+ SMA+ and CD68+ SMA+ "Smooth muscle cell (likely)" → "Smooth muscle cell";
    - CD20+ CD56+ and CD56+ MART-1+ SOX10+ in `cd45_missing` → NK cells, "the other side's markers are a
      brighter neighbour's spill".
- No changed cell is unexplained.

**Failed-parent rule (D20) and plexora-2a's CD45 condition.**
- `bench37/fired.py` wraps `engine.failedParents` and records what it finds. It finds no failed parent on
  lsp11385, on PTCL, or on any of the 36 simulated runs. That includes `cd45_gate_high`, `cd45_missing`,
  `cd20_failed` and `cd3_downregulated`.
- So the rule changes no cell on these sets. Every difference from main is a D17 or D19 rule-1 or rule-2 cell, or
  a merge knock-on from one.
- The condition, "runs with a working CD45 are identical except where a marker really failed", holds for the
  failed-parent rule.
- The direct-match rules do move cells where CD45 works. Those moves are D17's intended changes, listed above.

**CD45 status of the 338 lsp11385 CD138-only cells.**
- CD45 works in this image: 24.7% of cells are positive.
- In all 338 cells CD45 is measured and negative:
  - the gated value is at most 0.475, with a median of 0.28;
  - log raw values: median 6.25 and maximum 7.24, against a gate of 7.37;
  - only 3 cells are within 0.25 of the gate.
- Branch: "Plasma cell", `LINEAGE_INFERRED`, "CD45 negative (lineage inferred)". Main: "Epithelial (likely)".
- CD138 itself is positive in 39.4% of lsp cells (79,549), and only 2,578 of those are CD45+. Syndecan-1 is also on
  epithelia and on some melanoma, so CD138 alone with a working, negative CD45 is weak evidence for a plasma cell.
- **For the owner and plexora-2a (interpretation):** consider `specific: false` on `m:cd138`, as for vimentin. It
  would keep these "(likely)", or the earlier fill. It is a graph decision; I did not make it.

**D19 counts.**
- CD56 alone (sim): 411 cells, all plain "NK cells". Main had "NK cells (likely)". No NK-lineage type is left open,
  so D19 keeps no "(likely)".
- CD31 alone (sim): 1,014 "Immune (likely)" → "Endothelial". All 15,736 CD31-alone cells are Endothelial.
- CD68 alone:
  - sim's 7 are "Macrophage (likely)" again, as WP37b expected;
  - **lsp's 11 stay plain "Macrophage"** (`LINEAGE_INFERRED`, flagged `SIBLING_NOT_EXCLUDED`). WP37b expected
    "(likely)" there. No macrophage-lineage type is left open on lsp's panel, so D19 adds none;
  - lsp's CD45+ CD68+ cells read the same plain "Macrophage" (4 cells, `SIBLING_NOT_EXCLUDED`). CD68 alone still
    reads as CD45+ CD68+ does, which is what D19 asks. On main they were "Macrophage (likely)" (`LIKELY_BY_RANK`).
    The suffix only: no accuracy change.

### (4) Reports
- `WP37.md`:
  - the rule-1 table's CD68 (lsp), CD56, CD31 and Vimentin rows give the measured outcome;
  - the accuracy section has a WP37c rerun note.
- `WP37b.md`: the accuracy section and three "Left" items say what WP37c settled.
- `WP37c.diff` is written.

## Tests
**SCIMAP Pro** (`tests/test_autophenotype_direct_match.py`; every name cites BIOLOGIST-R5-08):
- `..._the_marker_graph_marks_vimentin_broad`: was xfail, now passes on the real graph;
- `..._wp37c_shipped_graph_vimentin_alone_likely_with_fap_or_pdgfra_fibroblast`;
- `..._wp37c_a_stale_graph_turns_rule_1_off_and_never_reads_a_missing_field_as_specific`:
  - graph stub stripped of `specific`;
  - exactly one "too old" log line;
  - `direct_match.off` is set, and no rule-1 row;
  - labels are identical to a run with rule 1 switched off;
  - Vimentin alone stays "Fibroblast (likely)", and SMA alone is not a rule-1 Smooth muscle cell;
- `..._wp37c_engine_says_the_direct_match_is_off_on_a_stale_graph`.

Run with `PYTHONPATH=<scimappro-nbreview>:<scimappro-nbreview>/tests` and the scimappro venv, on the 13 files
WP37b ran: `test_autophenotype_failed_markers`, `_direct_match`, `test_tl_autoPhenotype`,
`test_autophenotype_definitions`, `_neighbours`, `_rna`, `test_markergraph_checks`, `test_incremental`,
`test_reader_record`, `test_api_surface`, `test_docs_conventions`, `test_docstringExamples` and `test_ai_registry`.
Result: **2434 passed** (WP37b: 2430 passed and 1 xfailed).

**Plexora** (`tests/test_wp37_direct_match.py`):
- `..._wp37c_a_run_made_with_the_direct_match_off_is_computed_again_once_it_is_on`;
- `..._wp37c_engine_rules_off_reads_scimap_pro`.

The full `plexora/plugins/scimap/tests` run (`-p no:randomly`) gives **822 passed, 1 skipped, 1 xfailed**.

**biocognia-markers** (`PYTHONPATH=src`, scimappro venv):
- 366 passed, 51 skipped, 5 xfailed, with one test deselected.
- That test, `test_view.py::test_the_page_in_the_repo_shows_the_graph_it_ships`, **fails**: `docs/graph.html` was
  not regenerated in 4bc38e9. It has no `"specific"` and no 2026-11-30.
- The test does not finish. pytest builds a diff of two 3.6 MB strings, and I stopped it after 9 minutes at 100%
  CPU. A direct comparison confirmed that the page differs.

## Live check
- No client change, so `VERSION` is unchanged and there was no browser check.
- The server change (the identity facet) is covered by the tests above.
- The engine was run on real data: the bench, the stale-graph bench and the regression tool, as above.

## Left
- **biocognia-markers needs** `docs/graph.html` regenerated (`biocognia-markers view --shipped --out
  docs/graph.html --no-open`) and committed on `feature/broad-markers`. Until then its test suite hangs on that
  test. I did not edit it.
- **Owner decision:** should CD138 be `specific: false`? See (3). It is weak alone with a working, negative CD45,
  and is positive in 39% of lsp11385.
- **Owner decision:** lsp's CD68-alone cells read plain "Macrophage". That is right under D19's mechanism (no open
  alternative), but it is not the "(likely)" WP37b predicted from the test fixture.
- The tonsil cohort was not rerun. Its input is in this session's `review/inst`, and it was not in this row's
  scope.
- Nothing is committed: no commit, push or merge. Release order is unchanged: biocognia-markers 0.2.6, with the
  field, to PyPI before scimappro 0.1.35. plexora-2a should recheck `WP37c.diff`.
