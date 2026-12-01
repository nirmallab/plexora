# WP37g: failedParents guards, "or n more", lineage calls in the report

Repos:
- SCIMAP Pro `scimappro-nbreview` (feature/notebook-graph, on ad3ef12): the guards, the report sentence, the
  record's `lineage` count, versions, tests, CHANGELOG. `registry.json` was rebuilt and did not change.
- Plexora `plexora-nbreview` (feature/notebook-review, on 93eb5463): `labelbasis.parent_negative_line`, tests.
- biocognia-markers: not edited.

Nothing is committed (this run's instruction). `audit/build/WP37g.diff` holds both working trees against those
commits, for plexora-2a.

## What changed

### (1) failedParents guards: both built, gate-above still fires, so the rule stays on
- **Controls (autofluorescence).** `gatelocal.outsideLineage(document, markers, parent)` gives the panel's lineage
  markers outside the parent's lineage.
  - The lineage is every type owning the parent, its ancestors and its subtypes, with their own and member markers,
    and the markers the subset edges nest in the parent or its subtypes (not in its ancestors).
  - `parentSignal` reads them in the same cells. A control counts only where it is positive in under half of
    the reference cells (PanCK in a tumour core is not).
  - The record carries `controls` (marker → AUC) and their median `control_auc`.
  - `failedParents` fires only when `auc - control_auc >= 0.2` (`FAILED_PARENT_CONTROL`, setting
    `parentControlMargin`). With no usable control it does not fire.
- **Other lineage (neighbour bleed).** `other_lineage` is the share of the failed children's positive cells
  that are positive for another lineage's own marker.
  - Such a marker is the own marker of a type outside the lineage, `specific` not false. A graph without the
    field counts the marker.
  - A marker the graph allows or tolerates on the lineage's types is excluded. The graph tolerates CD31 on T and
    NK cells, so CD31 stays a control but is no other lineage's mark.
  - At 0.5 or more (`FAILED_PARENT_OTHER`, `parentOtherLineage`) it does not fire. With no such marker on the
    panel this guard is skipped.
- Each test records `held`: "signal", "no control", "control" or "other lineage". Either setting can be set to
  None to turn that guard off.
- Versions: the evidence stage moves to 6 and the assignment to 11, so kept runs recompute. The
  `markerGraph.engine` docstring and the CHANGELOG are updated.

| case (img2) | CD45 AUC | control (CD31) | other lineage | result | tumour cells immune (rule off) |
|---|---|---|---|---|---|
| gate above a real CD45 | 0.999 | 0.400 | 0.001 | fires; CD8/B/Mac named 100% | – |
| dead CD45 | 0.498 | 0.400 | 0.001 | held: signal; children suspect | – |
| rare_immune, PanCK+ | 0.542 | 0.478 | 0.957 | held: signal | 3 (3) |
| rare_immune, no marker | 0.526 | 0.516 (CD31, PanCK) | 0.0 | held: signal | 17 (17) |
| rare_af +0.10, PanCK+ | 0.869 | 0.802 | 0.957 | held: control | 18 (18) |
| rare_bleed +0.10, PanCK+ | 0.869 | 0.478 | 0.957 | held: other lineage | 3 (3) |
| rare_af +0.05 | 0.729 | 0.656 | 0.957 | held: signal | 7 (7) |
| rare_af/bleed, no marker; rare_af +0.15 | – | – | – | no candidate | unchanged |

- Before this package, rare_af +0.10 named 204-206 tumour cells immune and rare_bleed 204.
- Now the labels equal the rule-off run cell for cell. A test pins this for both cases.

### (2) `checks` and LIKELY_PARENT_NEGATIVE
WP37f did it: `_parentNegative` takes the reason. Its Plexora test already checks that the sum equals
`parent_negative_likely.cells`. I added the same equality to a SCIMAP Pro test.

### (3) "or n more"
Past three markers, `parent_negative_line` reads "Named although CD45, CD3, CD19 or 2 more read negative, ...". It
used to drop the rest silently. Lines with up to three markers are unchanged, and a single marker still links its
gate.

### (4) Lineage calls in the report
- The record's `parent_negative_likely` gains `lineage`: the cells among them whose outcome stays lineage, in all
  and per label.
- The D22 sentence now says so. PTCL (4 cores) reads: "1.4% were named although a parent marker is negative,
  labelled '(likely)' (lineage inferred, lower confidence); the lineage calls among them ('T cell (likely)',
  'Immune (likely)' and 2 more: 0.2% of cells) are counted above at a broader lineage, not as the likely type:
  check that marker's gate."
- On PTCL these are T cell 18, Immune 8, CD4 T cell 2 and Myeloid 1, out of 217 cells.

### (5) Bench (`bench37/runall_g.sh` with WP37f's `bench_f.py`, `cmp_g.py` → `run/cmp_g.txt`)
| set | cells | label / reason / outcome changes vs WP37f | failedParents candidates | fired |
|---|---|---|---|---|
| lsp11385 | 202,049 | 0 / 0 / 0 | 0 | 0 |
| PTCL (4 cores) | 15,108 | 0 / 0 / 0 | 0 | 0 |
| sim (36 runs) | 276,048 | 0 / 0 / 0 | 0 | 0 |

Accuracy is WP37f's (labels identical).

## Tests
**SCIMAP Pro.** Every name cites BIOLOGIST-R5-08.
- `test_autophenotype_failed_markers.py`:
  - `..._wp37g_autofluorescence_and_neighbour_bleed_do_not_fail_a_working_cd45[control-18 / other lineage-3]`:
    held for the right reason; labels identical to the rule off, with 18 and 3 tumour cells immune.
  - `..._wp37g_the_controls_and_other_lineages_come_from_the_graph`: CD45 → controls CD31, PanCK and others
    PanCK. CD3 → its ancestor CD45 and its subset CD8 are excluded, CD20 is a control. A `specific: false` stub
    drops PanCK; a graph without the field keeps it.
  - The gate-above test now checks the control and other-lineage values.
  - The rule unit test covers control, no control, other lineage, no other-lineage marker, and the settings off.
- `test_autophenotype_direct_match.py`:
  - `..._wp37g_checks_sum_to_the_record_and_lineage_calls_are_said_to_stay_lineage`.
  - The engine version tests now expect "11".
- The 13 files WP37c-f ran: **2455 passed**.

**Plexora** (`tests/test_wp37g_failed_parent_guards.py`, names cite BIOLOGIST-R5-08 wp37g):
- "or 2 more" past three markers;
- one to three markers unchanged;
- a version-10 Cell types run is computed again.
- `test_wp37f_parent_reason.py`'s version check now accepts 10 or higher.
- Full `plexora/plugins/scimap/tests`: **835 passed, 1 skipped, 1 xfailed** (WP37f: 831).

## Live check
There was no client change: the "Check these" line is server text and the client shows it unchanged. So
`VERSION` is unchanged and there was no browser check.

The engine ran on real data instead: lsp11385, PTCL, the 36 simulated runs, and plexora-2a's probes (`rare_af.py`,
`rare_bleed.py`, `ctrl.py`). The probes reproduce the row's numbers: CD45 0.999 vs CD31 0.40, and 0.869 vs 0.80.

## Left
- The "or n more" case did not occur in any bench set: every set has one negative parent marker. It is pinned by
  the unit test only.
- **For plexora-2a:** the controls include markers the graph tolerates on the parent's types (CD31 on T cells). On
  a real failed CD45 where CD31 is dim on T cells, this lowers the margin, which is the conservative side. No real
  failed-CD45 dataset was available to measure it.
- Release order unchanged: biocognia-markers `feature/broad-markers` → main → 0.2.6 on PyPI → scimappro 0.1.35.
- Nothing committed, pushed or merged.
