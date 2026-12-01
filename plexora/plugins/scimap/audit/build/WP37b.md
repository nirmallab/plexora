# WP37b: WP37 review fixes (owner decisions D18-D20)

Repos:
- SCIMAP Pro `scimappro-nbreview` (feature/notebook-graph) holds the engine changes.
- Plexora `plexora-nbreview` (feature/notebook-review) holds one test and the reports.

Nothing is committed (this run's instruction). The SCIMAP Pro diff for plexora-2a's recheck is in
`audit/build/WP37b.diff`. It leaves out the rebuilt `registry.json`, where only the docstring changed.
`WP37.md` is updated in place: the rule-2 table, the reference status, what ships, the extensions, the
workflow rule and the "Failed markers" section.

## What changed

### (1) D19: rule 1 keeps "(likely)" when it opens an alternative
- `direct._direct` passes `likely="LIKELY_ALTERNATIVE_OPEN"` when one type of the lineage the panel cannot measure
  is still open. This is what `_Patterns._leaders` does.
- CD68 alone now reads "Macrophage (likely)", reason `LIKELY_ALTERNATIVE_OPEN`, with the `LINEAGE_INFERRED` flag.
  That is the same label as CD45+ CD68+.
- SMA alone stays plain "Smooth muscle cell": no alternative is open.

### (2) A broad marker names no type
- New `direct.broadMarkers(inf, graph)` reads the marker graph field `specific: false`.
- Rule 1 names a type only when one of its positive own markers is not broad.
- No marker list is kept in SCIMAP Pro.
- **No clean field existed in the graph:**
  - the note and the caveats are free text;
  - the common/strong `also_on` edges would also catch SMA, CD68, CD56 and CD138, which D20 wants named.
- So the field has to be added in biocognia-markers. That edit was refused by the permission system (see
  "Left"), and nothing there was changed. The scimappro side reads the field and is tested with the field set. With
  the shipped graph, Vimentin alone still moves to "Fibroblast" until the field lands.

### (3) Rule 2 and `workflow=`
- Rule 2 already stopped for any document with written requirements (`inf.strict`). Every builder Custom tree
  writes marker lines, so it is off there.
- WP37b documents this in the `fibre` and `tl.autoPhenotype` docstrings, the CHANGELOG and `WP37.md`, and pins it
  with tests.
- A workflow of bare names only is automatic mode, rule 2 included.
  - I first turned rule 2 off for every `workflow=` document. That broke the existing test "the knowledge base's
    workflow passed back unchanged is automatic mode", so I reverted it, and the behaviour is unchanged.

### (4) `WP37.md`
- The "Why rule 2 is narrower" table is fixed:
  - row 2 is now "CD45-negative excluded, but spill and neighbours calls overridden" (`KEPT = ()`);
  - row 3 (shipped) has its own numbers.
- It now says that lsp11385 is the owner's tree, not independent, and that PTCL is the independent evidence.
- What ships on the fixture: rule 2 moves 15 of 200 planted SMA+ lineage cells, and 71 stay through
  `RESOLVED_SPILL` (70) or `RESOLVED_NEIGHBOURS` (1). This was recounted on this tree.
- Rule-1 and rule-2 extensions beyond D17 are listed with counts per marker: CD68 tonsil, CD138 lsp (CD45
  negative), CD56, CD31, CD45+ SMA+ → Immune, SOX10/MART-1 + SMA+ → Melanocytic, CD21 → FDC, and others.

### (5) D20 failed markers: contained fix built
- New `engine.failedParents`, run right after `gate_check`. In an image, a parent is failed when:
  - at most 1% of the cells are positive for it (`parentMaxShare`; `None` turns the rule off);
  - at least `subsetBlame` of its three or more judged children fail there.
- A failed parent is suspect (read as unmeasured) and its children are not. Each such child pair is marked
  `parent_failed`, and `gate_check["failed_parent"]` lists the parents per image.
- The log and the report sentence name it as a failed stain.
- The evidence stage moves to version 4, and the assignment stage to version 7. `hl.markerGraph.engine()` returns
  `{"version": "7", "rules": [..., "failed_parent"]}`.
- What it does not cover, with a proposal, is in `WP37.md` under "Failed markers":
  - a parent with fewer than three judged children;
  - a failed marker that is nobody's parent.

### CHANGELOG
- The D17 entry is rewritten for D19, the broad-marker rule and the workflow rule. The version moves to 7.
- A new entry covers the failed parent.

### Plexora
- No production change. Its version guard picks up engine version 7, so a Cell types run kept under WP37's rules
  (6) is computed again.
- New test for that.
- No client change, so `VERSION` is unchanged.

## Tests

**SCIMAP Pro.** All tests name BIOLOGIST-R5-08, the row's finding; D19 and D20 appear in the names.

`tests/test_autophenotype_direct_match.py`:
- `..._d19_cd68_alone_reads_as_cd45_cd68_does` (replaces the CD68 "Macrophage" test): both read "Macrophage
  (likely)", and rule 1 is still recorded.
- `..._a_marker_the_graph_marks_broad_names_no_type`: `broadMarkers` reads `specific: false`.
- `..._vimentin_alone_stays_fibroblast_likely`: with the graph field set, Vimentin alone stays "Fibroblast
  (likely)". With it unset, rule 1 moves it. SMA alone is still Smooth muscle cell.
- `..._the_marker_graph_marks_vimentin_broad`: xfail, non-strict, until biocognia-markers has the field.
- `..._rule_2_is_off_on_every_custom_workflow_run`: `fibre` moves nothing, no "SMA unexplained", and B_SMA cells
  can be "Smooth muscle". Automatic on the same data moves SMA+ CD45+ CD20+ to B cell.
- `..._a_workflow_of_bare_names_is_automatic_mode_rule_2_included`.
- The engine version test now expects 7 and `failed_parent`.

New `tests/test_autophenotype_failed_markers.py`:
- a failed CD45 reads as unmeasured, not its children, and img2's CD8, B and Mac cells are named;
- before the fix (rule off), the children were flagged and the cells were not named;
- a parent with one judged child is not blamed (the limit);
- a good panel has no failed parent;
- unit tests of the rule: signal, fewer than three children, off.

Run with `PYTHONPATH=<scimappro-nbreview>:<scimappro-nbreview>/tests`, scimappro venv:
- passed: `test_autophenotype_failed_markers`, `_direct_match`, `test_tl_autoPhenotype`,
  `test_autophenotype_definitions`, `_neighbours`, `_rna`, `test_markergraph_checks`, `test_incremental`,
  `test_reader_record`, `test_api_surface`, `test_docs_conventions`, `test_docstringExamples`, `test_ai_registry`;
- result: 2430 passed, 1 xfailed;
- `test_autophenotype_perf` (1M cells): passed, 29.9 s;
- `test_ai_registry` passed once `tools/buildRegistry.py` had rebuilt the registry.

**Plexora.**
- `tests/test_wp37_direct_match.py::test_biologist_r5_08_wp37b_a_cell_types_run_from_the_wp37_rules_is_computed_again`.
- `test_wp37_direct_match`, `test_wp36_label_basis`, `test_strict_celltypes` and `test_celltype_names`: 45 passed.
- The full `plexora/plugins/scimap/tests` run (`-p no:randomly`) gave 815 passed, 1 skipped, 1 xfailed.

## (6) Regression and accuracy (scratchpad `wp37b/`)

### `tools/autoPhenotypeRegression.py`, this tree against WP37's run (`wp37/reg_after.pkl`)
`.timings` and `.graph.package` are ignored. SCIMAP Pro main has not moved since WP37's run: e1f0ba6, the same
before-files.

These cases are identical:
- `example` and `example_tonsil`;
- `protein_failed_CD3` and `protein_failed_CD20` (the failed-parent rule does not fire on them);
- `agreement`, `breast`, `liposarcoma`, `likely_none`, `melanoma`, `noguess_nofold`, `nolinear`, `nostates` and
  `stroma`.

Every changed cell, auto arm (the replay arm is the same):

| case | cells | change | why |
|---|---|---|---|
| `rna` | 7 | CD68+: Macrophage → Macrophage (likely) | D19 |
| `protein_default`, `balanced`, `exploratory`, `fixed` | 1 each | CD68+: Macrophage → Epithelial | D19 makes it "Macrophage (likely)" again. It is then a stray label merged into its Epithelial neighbours, as on main |

### Against SCIMAP Pro main (`wp37/reg_main.pkl`)
- The label changes are exactly WP37's list, minus the CD68 ones, which are back to main's labels:
  - SMA alone;
  - CD45+ SMA+ lineages → Immune, Treg or Myeloid;
  - CD56 alone → NK cells;
  - the breast and liposarcoma SMA+ Vimentin+ cells;
  - Vimentin alone in `protein_stroma` (until the graph field lands).
- `protein_default`, `balanced`, `exploratory` and `fixed` now differ from main in one cell's competing list, the
  flag counts and the `direct_match` record. The label does not differ.
- `rna`: 7 cells keep main's "Macrophage (likely)". Only the reason (`LIKELY_ALTERNATIVE_OPEN` instead of
  `LIKELY_BY_PROPORTION`), the competing list and the rationale differ.

### Accuracy on lsp11385, PTCL and the simulated set: not rerun
**Update (WP37c):** the inputs were rebuilt and the runs done. See `WP37c.md`, section (3). In short:
- lsp11385 and PTCL give exactly WP37's labels.
- sim differs from WP37 in 8 cells: 7 CD68-alone cells are "Macrophage (likely)" again (D19), and 1 CD31+ CD68+
  cell follows them through the merge.
- The failed-parent rule fires on none of the three.

The text below is what WP37b could say then.

The inputs were in session b3cc0559's scratchpad, which has since been deleted:
- `bench/lsp11385_gated.h5ad`;
- `uq/ptcl/ptcl6.h5ad` (the gated 4-core subset);
- `uq/sim.py`.

Those runs failed with FileNotFoundError, and nothing was faked. What can be said without them:
- D19 changes only the "(likely)" suffix. The accuracy scripts ignore it (`base()` strips " (likely)"), so D19
  cannot change any accuracy figure.
- The broad-marker rule does nothing until the graph field exists.
- The workflow rule is unchanged behaviour.
- The failed-parent rule could change these benchmarks only where a parent marker is at most 1% positive in an
  image while three or more of its children fail. That is untested on them.

## Live check
- No client change, so no browser check.
- The engine was exercised directly:
  - `wp37b/failed.py`: before and after on `failed_CD3`, `failed_CD20`, CD45 at the top and CD3 at the top;
  - `wp37b/probe.py`: plexora-2a's probe, adapted to the new `_direct` signature. CD68_only and CD45_CD68 both
    give `{'Macrophage (likely)': ...}`, reason `LIKELY_ALTERNATIVE_OPEN`.

## Left
- **biocognia-markers field.** The permission system refused edits to `../biocognia-markers`. A scripted edit was
  denied first, then `Edit` on `graph.py`. One `schema.json` edit went through and I reverted it, so the clone is
  clean. Wanted (its own commit, version stays 0.2.6):
  - `graph.py`: add `"specific"` to `MARKER_FIELDS`, after `"spillover_prone"`, and add a docstring bullet: false
    for a lineage marker too broad to name its family alone;
  - `schema.json`: marker property `"specific": {"type": "boolean"}`;
  - `data/graph.json`: `"specific": false` on `m:vim`, plus a changelog entry and a graph version bump;
  - `docs/graph.html`: regenerate if wanted.
  Then the xfail test passes, and `protein_stroma` stops moving Vimentin alone.
  **Done (WP37c):** the lead committed the field on `feature/broad-markers` (4bc38e9). The test passes, and
  `protein_stroma`'s cell is "Fibroblast (likely)" again, as on main.
- **Accuracy reruns** on lsp11385, PTCL and sim need their inputs rebuilt (see above). **Done in WP37c.**
- **Under D19, CD56 alone (sim 411) and CD31 alone (sim 1,014)** may go back to "(likely)" where their lineage still
  has one open type. This is unverified for the same reason. The regression's 3 CD56 cells did not change.
  **WP37c:** neither does. All 411 CD56-alone cells read plain "NK cells", and all 1,014 CD31-alone cells read
  "Endothelial".
- **Failed markers not covered** (proposal in `WP37.md`):
  - a parent with fewer than three judged children;
  - a failed marker that is nobody's parent.
- plexora-2a should recheck `WP37b.diff` before the merge to main. Release order is unchanged: biocognia-markers
  0.2.6 to PyPI before scimappro 0.1.35.
