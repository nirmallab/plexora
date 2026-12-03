# Gating v6: which gate is wrong, and an Opus reviewer

Status (2026-12-02): R1 failed its bars and its code is deleted; the revised
look failed 6.4, and so did the `screen_check` look re-tested against it.
Results and what they leave open are in section 10. The person's answers are
in section 8. Follows GATING_ENGINE_V6_PLAN.md section 9.

## 1. The question

The panel screen (`autogate/screen.py`, VERSION 3) finds conflicts between
gates, then has to say which gate a conflict belongs to.

Take "CD3E is positive in 98 % of CDX2's clear positives". That one fact has
five explanations:

1. CD3E's gate is too low: its haze in the epithelium passes the gate.
2. CDX2's gate is too low: its "clear positives" include T cells.
3. **The cells, not the gates.**
   - Segmentation merged a T cell into an epithelial cell.
   - Light spills from a touching cell.
   - Channel crosstalk.
   - Autofluorescence bright in both channels.
4. **The relation does not hold in this tissue.** Examples: CD4 on
   macrophages, CD11c on activated T cells, keratin in some sarcomas.
5. Both gates are wrong.

Today the screen picks between 1 and 2 by counting partners. A marker blamed
by two or more partners is the suspect. Explanations 3–5 are never named.

This plan covers:
- how to attribute a conflict when partners are few or missing;
- what the screen must say when it cannot attribute one;
- an Opus reviewer on top;
- how all of it is tested, with bars set before any run.

## 2. Measured facts this plan starts from

**Coverage.** Usable references per marker, as the screen sees them:
partners in the graph that are gated, with at least 100 clear cells.

| usable references | LSP35766A (33 gated markers) | lsp11385 (33) |
|---|---|---|
| none | 9: CD206, CD21, CD69, Ki67, NGFR, Rb, TUBB3, VIM, cKit | 3: CXCL10, PCNA, PDL1 |
| one | 8: CD34, GZMB, HLAA, HLADRA, IBA1, PDPN, aSMA, bCAT | 5: CD138, Ki67, NGFR, SOX9, TubbIII |
| two or more | 16 | 25 |

Under the rule "two independent sources", 17 of LSP35766A's 33 markers can
never be flagged. Inside a 36-marker panel, most state and function markers
are a small panel.

**Partners that are not independent.** "Independent" today means different
partner names. Several pairs of named partners share their clear-positive
cells (Jaccard overlap):

| image | pair | shared |
|---|---|---|
| lsp11385 | MART1 / SOX10 | 0.43 |
| lsp11385 | CD4 / CD3e | 0.41 |
| lsp11385 | MART1 / TubbIII | 0.38 |
| lsp11385 | Ecad / CD138 | 0.37 |
| lsp11385 | Ecad / MART1 | 0.33 |
| LSP35766A | CD4 / CDX2 | 0.33 |

A marker blamed by MART1, SOX10 and TubbIII is blamed by one tumour
population, counted three times.

**A suspect can depend on another marker's gate.** In the live v6 run, panCK
was not flagged at the very gate it was flagged at in v5's run. Its partners'
gates had moved (CD11c 5.21 to 5.98), and its evidence fell to one partner.

**The live screen's two suspects were not too low** (the person,
2026-12-02):
- CD3E at 5.12 is mostly right. Its conflicts with CDX2 (98 %) and CD20
  (62 %) belong to something other than CD3E's gate.
- CD11b at 5.43 is slightly too high; the person would set about 5.25. One
  piece of the screen's evidence pointed that way (CD66b, a positive
  reference: only 27 % of its clear cells CD11b-positive, direction high),
  but the screen labelled CD11b a failed stain on its separation (AUC 0.58).
- Both blind readers called both gates too low. The `screen_check` answer has
  no "too high", and its gallery shows only positives, which cannot show a
  gate that is too high.
- The looks have now been shown three gates that were not too low: CD4
  (Phase 2), CD3E and CD11b (Phase 4). They said "too low" all three times.

**A known false-alarm pattern.** VERSION 1 flagged SOX9 and NGFR on
lsp11385 at the person's gates, each blamed by CD45 alone. Any rule that lets
one partner suffice must not bring them back.

**What biocognia-markers already has:**
- `scoring.gate_check`: subset purity. When chance alone could nest every
  positive, it calls the pair inconclusive, not failed.
- `scoring.gate_local`: rescues a suspect whose positives are above their
  local background.
- `inference.spill_suspect`: a positive marker a brighter neighbour explains.
- `uncertainty.reference_evidence`: the boundary two reference populations
  place, with a spatial-block bootstrap.

## 3. Attribution: the signals, by how many partners they need

Every signal is computed from numbers. None sets or moves a gate.

### 3.1 Inside one pair (works with two markers)

For an exclusive pair A, B, let O be the cells both gates call positive.

- **S1, where the disputed cells sit in each marker's own distribution.**
  - For each side X, measure how far above X's gate the cells of O sit,
    relative to X's own isolated positives (X+ and not other+):
    `d_X = median_O(x − g_X) / median_own(x − g_X)`.
  - **How to read it:**
    - d near 0: O sits at X's gate, so X is admitting those cells.
    - d near 1: O looks like X's own positives.
  - **What each outcome means:**
    - A near 0, B near 1: A's gate is wrong.
    - Both near 1: real double positives (explanation 3 or 4), not a gate.
    - Both near 0: shared haze or autofluorescence, or both gates low.
  - This is the main new signal, and it needs no third marker.
- **S2, cost to resolve.**
  - For each side, find the smallest raise among the gates the engine already
    holds (its runner-up candidates) that brings the overlap under
    `excl_share`. Record the share of its own isolated positives that raise
    would lose.
  - The cheaper side is the likelier wrong one.
  - S1 and S2 must agree before a pair alone may blame a side.
- **S3, spill.** The share of O's A-calls that a brighter A neighbour
  explains (`spill_suspect`); the same for B. Spill on one side names the
  cells, not a gate (explanation 3). That side is reported "positive by spill
  here", and the look decides.
- **S4, normalised share asymmetry.** A's share of B's clear positives over
  A's own positive fraction, against the reverse. Weak alone: a big bright
  population spills into a small one. It is a tie-break only.

### 3.2 Before any pair is read: cells that are no reference

- **S5, promiscuous cells.** A cell positive for three or more mutually
  exclusive lineage markers at their clear levels is a merge, debris or
  autofluorescence, not a type.
  - It is removed from every reference set before S1–S4.
  - Its share is reported per image: a QC finding, not a gate finding.
  - When O is mostly such cells, the pair is "cells, not gates".

### 3.3 Across the panel (three or more markers)

- **T1, triangulation by population, not by name.**
  - Partners are merged into populations: connected components of their
    clear cells with Jaccard overlap of 0.3 or more.
  - A marker in conflict with two or more populations that do not conflict
    with each other is the suspect.
  - CD3 / CD8 / CD20 is then one T population and one B population, not
    three.
- **T2, down-weighting suspects.**
  - A partner that is itself suspected, on evidence not involving A, counts
    less as a reference for A.
  - Reweight and recompute, at most 3 rounds. It must converge; a test proves
    it does.
  - A two-marker cycle (A blames B, B blames A, nothing else) is settled by
    S1 and S2, or left undetermined.

### 3.4 With no partner

- **P1, the marker's own record.** Each of these is a prior that ranks; it
  never flags alone:
  - its state;
  - the candidates' posterior split (CD11c: "5.98 P 0.47 vs 5.5 P 0.45");
  - its distance from the GMM gate and from the background ceiling;
  - QC's stain verdict (real, contested, failed).
- **P2, space.** Positives crowded on the edge (exists), uneven across tiles
  (the engine's `spatial_tiles` check), or inside QC's artifact regions.
- **P3, across images** (dataset scope only): the same marker's gate out of
  line with its aligned images.
- **The look.** L3 (overview plus random positives) is the only
  partner-free look. The person chose to show it to markers with no partner
  that end in review (section 8, answer 4). Two changes come first, and it
  must pass the bar in 6.4 before it is shown:
  - the answer gains `gate_too_high`;
  - a second gallery shows random cells just below the gate, the only way to
    see a gate that is too high.
  If it fails 6.4, those markers are listed as "not judged (no partner)"
  and shown nothing.

### 3.5 What a conflict is called

Each conflict is one of six:
- `A`
- `B`
- `both`
- `cells` (S3 or S5)
- `relation` (both sides look like real positives, S1 near 1 on both, and the
  edge is low-confidence or tissue-dependent)
- `undetermined`

Each marker is one of three:
- **suspect**, with a direction;
- **not suspected**;
- **not judged**, with the reason:
  - not in the graph;
  - no gated partner;
  - partners failed;
  - too few clear cells;
  - only undetermined conflicts.

"Not judged" is shown in the review order. It is never shown as cleared.

**Where the two non-gate classes go** (section 8, answers 3 and 5):
- `cells`: listed in the gating report, and written to the active QC result
  as per-cell reasons at the "noted" level (kept, recorded, never excluded),
  one reason per kind: merged cells (S5) and spill (S3). Gating never removes
  a cell.
- `relation`: written to the learned overlay of biocognia-markers as
  `weak_contexts: [<tissue>]` on that edge.
  - It is written at the lowest trust rung, `source: data`. That rung exists
    for edges learned from data (`discover.py` writes them).
  - It is never `exclude_contexts`, which needs cited evidence. A weak edge
    still counts, with less weight, in this tissue only.
  - It goes in the overlay's journal, and one `overlay.revert` undoes it.
  - When the person agrees in the review, it is raised to `source: user`.
    Another image of the same tissue breaking the same edge adds to its
    support.
  - This way biocognia-markers learns tissue exceptions from every run.

The overlay is shared by every image of that tissue, so a wrong `relation`
call would weaken a true edge everywhere. Its bar is in 6.1 (coexpression
and the true-gate cases): until it passes, `relation` is listed and nothing
is written.

### 3.6 The suspect rule (VERSION 4, proposed)

A marker is a suspect when any of these holds:
1. two or more populations blame it (T1);
2. one population blames it, S1 and S2 both point to it, and S3 and S5 do
   not explain the overlap;
3. its stain evidence (separation, edge) and one population agree.

Rule 2 is what lets one-partner markers be judged. It is exactly what
brought SOX9 and NGFR on lsp11385 in VERSION 1, so it carries its own bar
(section 6).

## 4. Small panels and missing partners, case by case

| case | what the screen can use | what it says |
|---|---|---|
| one marker | P1–P3 only | not judged (no partner) |
| two markers, exclusive (CD3, CD20) | S1–S5 | `A`, `B`, `cells`, `relation` or `undetermined`; a suspect only by rule 2 |
| two markers, nested (CD3, CD8) | gate_check purity with its chance guard, plus S1 on the parent | see below |
| two markers, coexpressed | S1 on the reference cells | A's clear cells called B-negative, with B near its gate there: B too high |
| three markers, two of them nested (CD3, CD8, CD20) | one T population and one B population (T1 sees one, not two) | falls back to the pair rules: no double count |
| a partner present but failed or a failed-stain suspect | left out as a reference (exists) | that partner counts as missing |
| a partner whose own gate is wrong | T2 reweighting; S1 shows the partner side near its own gate | blame moves to the partner, or undetermined |
| marker not in the graph (custom names) | P1–P3 | not judged (not in the graph); its name is listed, so the graph can learn it |
| rare population (FOXP3 ~3 %) | its own positives may be under `subset_min_cells`, but as a partner its clear cells may be few too | not judged (too few cells), not cleared |
| ubiquitous marker (HLA-A, VIM) | the graph should hold no exclusive edges for it; its positive references only | ok as is; checked by a test |
| two gates wrong in one pair | S1 near 0 on both sides | `both` |
| tissue where an edge fails (CD4 on macrophages) | S1 near 1 on both sides, edge confidence | `relation`, routed to a person, never a gate verdict |

For the nested pair: CD8+ cells outside CD3+ are read by where CD3 sits in
those cells.
- CD3 just below its gate: CD3 is too high.
- CD3 at its background: CD8 is too low, or real CD8 outside T cells (NK
  cells), which goes to the look.
- When CD3 covers most cells, nesting is uninformative and the pair is
  inconclusive (gate_check's rule).

## 5. The Opus reviewer

**Why try it.** Haiku reading VERSION 2's table lost to the code rules. Opus
and Sonnet were in the plan and were never run. The reviewer's job is the one
the rules do worst: naming the side of a conflict, and knowing when a
tissue breaks an edge.

**What it reads:**
- the tissue and disease;
- the panel and the graph edges used;
- per marker: gate, state, candidate split, positive fraction, background
  ceiling, QC stain verdict;
- the conflict table with S1–S5, T1 and T2, including evidence below
  threshold;
- the promiscuous-cell share;
- the coverage table with each "not judged" reason.

It never sees the person's verdicts or another run's results.

**What it may ask for** is a fixed menu, computed by code. There are at most
3 rounds:
- `pair(A, B)`: S1–S4 in finer bins, and A's histogram in B's clear cells;
- `at_candidate(X, k)`: the conflict table with X at its k-th candidate,
  only candidates the engine already holds;
- `population(P, Q)`: the reference overlap between P and Q;
- `spill(X)`: spill shares by neighbour;
- `cells(A, B)`: where O lies, by tissue region and edge distance.

**What it answers** is typed JSON:
- per conflict: one of the six classes, with the metrics it rests on;
- up to 8 suspects, each with a direction and the picture to show;
- the markers it cannot judge, and why.

Every metric it cites must be in what it was given, checked by code in the
style of scimappro's `check_claims`. It never names a gate value. It cannot
override the two blind readers of a check.

**Where it sits:** between `screen.screen` and the `screen_check` packets.
It would be a new text-only packet kind on its own task, so it does not break
`image_inspection`'s shared schema. Testing runs offline first, with Opus
subagents and no credits.

**Cost:** a dossier of about 15–25 k tokens for 36 markers, up to 3 rounds,
2 draws.

## 6. Tests and bars (set before any run)

**Arms:**
- R0: VERSION 3 (today);
- R1: VERSION 4 code rules (section 3);
- R2: R1 plus the Opus reviewer;
- R3: R1 plus Sonnet, for cost.

### 6.1 Synthetic

The data is `make_gating_project`, extended. Every case runs on 5 seeds.

**Panels:**
- {CD3, CD20}
- {CD3, CD8}
- {CD3, CD8, CD20}
- {CD3, CD8, CD20, CD4, FOXP3}
- the same with CD20 renamed to a name the graph does not know

**Perturbations:**
- each marker low and high by 0.5 and 1.0 log;
- the partner wrong and the marker right (CD20 low: is CD3 blamed?);
- both in a pair low.

**New scene variants:**
- `spill`: CD3 light bleeds into touching cells;
- `doublets`: 5 % of labels merge a T cell and a B cell;
- `crosstalk`: CD20's channel carries 5 % of CD3's;
- `coexpression`: a real CD3+CD20+ population.

**Bars for R1:**
- One gate wrong (0.5–1.5 log): the right side is named in at least 90 % of
  cases. Undetermined is allowed in at most 25 %; a wrong side in at most 5 %.
- Partner wrong, marker right: the marker is blamed in at most 10 %.
- `spill`, `doublets`, `crosstalk`: called `cells` in at least 80 %, and a
  gate blamed in at most 10 %.
- `coexpression`: called `relation` or undetermined in at least 80 %, and a
  gate blamed in at most 10 %.
- True gates: zero suspects on every panel and seed.
- Every unjudged marker says why, and none reads as cleared.

### 6.2 Real data

The two images with truth here: lsp11385 (33 hand gates) and LSP35766A
(5 verdicts).

**lsp11385:**
- false alarms at the person's gates: at most 2 of 33 (R0: 1). SOX9 and NGFR
  must not be among them;
- one gate moved by 0.5: at least 15 of 66 caught (R0: 5), direction right in
  at least 80 %;
- **new: two gates moved, a marker and one exclusive partner (0.5 each way,
  60 seeded pairs).** The moved marker is named in at least 70 %, and the
  partner left at the person's gate is blamed in at most 10 %.

**LSP35766A** (7 verdicts: the 5 of v5's run, and CD3E and CD11b at v6's
gates):
- at v5's final gates: at least 3 of the 4 wrong markers, as R0, and CD4 not
  flagged;
- at v6's final gates:
  - CD3E is not a suspect. Its conflicts with CDX2 and CD20 are called `B`,
    `cells`, `relation` or `undetermined`, never `A` (R0 got this wrong);
  - CD11b is not called low or failed. High, or not suspected, passes;
  - panCK flagged is reported, not a bar. It was found by looking.

**Overfitting.**
- Both real images were used to build VERSION 2 and 3.
- The single-gate numbers above are a no-regression check.
- The gain must show on the synthetic matrix and on the new two-gate moves,
  which were never used.
- A third image with verdicts, not from LSP, is required before any release.

### 6.3 The reviewer (R2 against R1)

- At least 10 points better on the combined attribution score of 6.1 and
  6.2.
- No more false alarms at lsp11385's person's gates than R1.
- Its two draws agree on at least 80 % of suspects.
- 100 % of cited metrics are found in its dossier.
- If R3 (Sonnet) is within 3 points of R2, use Sonnet.

### 6.4 The look, revised (`gate_too_high` and the below-gate gallery)

The 7 LSP35766A verdicts, each at the gate the verdict was given on:
- Ecadherin (low) and CD11c (low, 5.21), at v5's gates;
- panCK and CD19 (failed), at v5's gates;
- CD4 (right, 7.24), at v5's gates;
- CD3E (right, 5.12) and CD11b (high, 5.43), at v6's gates.

Two blind Opus readers each, offline, with no credits. Bars:
- right on at least 6 of 7, counting only answers the two readers agree on;
- "too low" never said of CD4 or CD3E;
- CD11b called too high or usable.

The set is small and the person has seen every case, so a pass allows the
look, and is not proof that it works. Its live record is kept per marker in
the review list.

**On fail:**
- R1 fails: VERSION 3 stays, and R1's code is deleted.
- R2 fails: code rules only, and the reviewer is deleted.
- 6.4 fails: no look for markers with no partner. The `screen_check` look for
  screen suspects is then re-tested against 6.4 as well: it has been wrong on
  every gate that was not too low.
- Numbers go to GATING_ENGINE_V2.md section 5 either way.

## 7. Order of work

1. **Measurements only.** S1–S5, populations, coverage and the conflict
   table, written to the screen's result. No suspect changes. Unit tests on
   the synthetic panels.
   - **1b. The revised look** (6.4), offline, alongside.
2. **The new scene variants and perturbations,** and the offline bench
   `panel_screen.py attribution`.
3. **R1: the suspect rule and conflict classes.** Run the bars in 6.1 and
   6.2, then keep it or delete it.
4. **R2/R3 offline:** blind subagents read the dossiers. Bars in 6.3.
5. **Wire what passed into v6:** the packet kind, the task, and the review
   order showing "not judged". Then the live A/B from the v6 plan.

## 8. The person's answers (2026-12-02)

1. **CD3E (5.12) and CD11b (5.43):** CD3E is mostly right. CD11b is slightly
   high; they might set it to about 5.25. Gates not changed. Both are now
   verdicts in 6.2 and 6.4.
2. **A third image with verdicts, not from LSP:** no answer yet. Still
   required before any release.
3. **"Cells, not gates" findings:** pass them to QC too. Per-cell reasons in
   the active QC result, section 3.5.
4. **Markers with no partner that end in review:** show them the look, once
   the revised look passes 6.4. See 3.4.
5. **Tissue exceptions:** whatever is best long term, since biocognia-markers
   keeps improving. They go into its learned overlay, weak and at the lowest
   trust rung, journaled and reversible, as section 3.5 says.

## 9. Build log (2026-12-02)

Built as `autogate/attribution.py`, read by `screen.py` under `PARAMS["rule"] = "v4"`.
The default stayed "v3". Both rules were computed from the same evidence and
reported side by side. Bench: `tools/bench_gates/panel_screen.py attribution`.
The scenes were `tests/autogate_fixtures.attribution_scene`, which was table
only and took 8 s for one seed of the whole matrix. **All of this was deleted
on 2026-12-02 (section 10).**

**Changed from section 3 while building.** All of these were found on the
synthetic scenes, before any real image was run under v4.
- **S1 is read cell by cell, against the marker's background.**
  - The planned ratio (disputed cells against the marker's own positives)
    fails for a gate deep in its background. Its own positives are then
    background too: FOXP3 at 85 % positive read as "real double positives".
  - S1 now places each disputed cell in spreads above the marker's
    background, measured among the partner's clear cells (lower half), and
    calls the pair from the shares:
    - m admits p's cells;
    - p admits m's;
    - both real;
    - both background.
  - With both gates low, the disputed cells are two groups, which one median
    cannot show.
  - Thresholds: background under 1.5 spreads, real from 2.0, majority 0.6,
    "both" when each side admits 0.25.
- **S2 counts only real positives** (2 or more spreads above the
  background). A gate in the background admits cells whose loss costs
  nothing.
- **S3 is a neighbour-enrichment test, not `spill_suspect`.** The per-cell
  rule calls a dim cell beside a bright one spill, which is exactly what a
  gate in the background produces.
  - It now asks whether the disputed cells touch the other side's cells more
    often than their own population does.
  - It is read only when the disputed cells are the other side's real cells.
- **New S6, crosstalk.**
  - The test: within the partner's positives, the marker rises with the
    partner (Spearman 0.5 or more, and 0.3 more than within the partner's
    negatives), and its calls there sit in its background.
  - A conflict whose disputed cells are mostly ones another conflict of the
    same marker put down to the cells takes that call. CD3's crosstalk also
    shows as CD20 in CD4 and CD8 cells.
- **A conflict classed B moves to the partner** as `transferred` evidence,
  unless the partner's own conflicts already put those cells down to the
  cells. The graph lists FOXP3 under CD4 but not CD4 over FOXP3, so CD4 too
  high shows only through FOXP3's conflict.
- **Weak conflicts count under v4 only when S1 and S2 name the marker.**
  These are conflicts below the screen's thresholds: exclusive share 0.1,
  subset inside under 0.7, reference inside under 0.75.
- **Partners isolation leaves too few cells of are read unisolated under v4.**
  S3 judges spill. v3 still drops them.
- **Nested and reference pairs read the marker against its exclusive
  partners' cells, where it has any.** The planned `position_below` read the
  weak synthetic CD4 as "between".

**How the matrix is scored.**
- Moves are 0.5, 1.0 and 1.5 log each way, the plan's 0.5–1.5 range. The
  scene's populations sit far apart, so many moves change no call. A move
  that changes the calls of under a tenth of the marker's positives is not
  scored (270 of 510).
- Cases are split by **observable**: whether any relation in the panel
  breaks when the gate is wrong that way. No relation can show CD20, CD8 or
  FOXP3 too high, or CD3 too low beside CD8 alone.
- Stress variants at 3 times the plan's size are reported apart, because at
  the plan's sizes spill, doublets and coexpression raise no conflict. At 3
  times, spill makes CD3 positive in 87 % of cells: that shifts the whole
  background above the gate, which is a gate too low for that image, not a
  cell problem. It is not used.

**Synthetic results, 5 seeds (bars from 6.1):**

| | v3 (R0) | v4 (R1) | bar |
|---|---|---|---|
| one gate wrong, all 240 cases: right | 23 (10 %) | 126 (52 %) | 90 % |
| observable 160: right | 23 (14 %) | 126 (79 %) | 90 % |
| observable: none | 86 % | 21 % | 25 % or less |
| wrong side | 0 | 0 | 5 % or less |
| another marker blamed | 0 | 0 | 10 % or less |
| true gates, 25 scenes: any suspect | 0 | 0 | 0 |
| crosstalk: a gate blamed | 10 of 20 | 0 of 20 (all `cells`) | 10 % or less |
| spill, doublets, coexpression (plan sizes): a gate blamed | 0 | 0 | 10 % or less |
| coexpression ×3: a gate blamed | 10 of 20 | 1 of 20 (`relation` 24, undetermined 6) | 10 % or less |
| CD3 and CD20 both 1.5 low: both named | 0 of 15 | 15 of 15 | |
| unknown name | | "not in the graph" | says why |

**R1 fails the recall bar**: 79 % of observable cases, 52 % of all. Every
other synthetic bar passes. Its 34 observable misses:
- CD3 +1.5 with no CD4 in the panel: CD8 T cells are CD3's brightest, and CD8
  is the only reference;
- CD4 +0.5: a weak marker, its positives under 2 spreads above background;
- FOXP3 −0.5: a rare marker, false positives about 1 % of cells.

These were not tuned further: the real images decide.

## 10. Results and decision (2026-12-02)

### 10.1 R1 on the real images

**lsp11385** (`panel_screen.py truth lsp11385 … --shift 0.5 --full --pairs 60`):

| | R0 (v3) | R1 (v4) | bar |
|---|---|---|---|
| false alarms at the person's gates | 1 of 33 (TCF1) | 10 of 33 | 2 or fewer, not SOX9 or NGFR |
| one gate moved 0.5: flagged | 5 of 66 (4 right way) | 18 of 66 (16 right way) | 15, with 80 % right way |
| of those, not already flagged that way at the person's gate | 5 | 8 or 9 | |
| two gates moved (60 pairs): the moved marker named | 9 of 120 (7 right way) | 40 of 120 (37 right way) | 70 % |
| two gates moved: the marker left at its gate blamed | 5 of 60 | 0 of 60 | 10 % or less |

R1's false alarms: CD163, CD3e, CD4, CD45, CD68, CD8a, LAG3, NGFR, SOX9,
TCF1. They inflate the single-move count. A marker already flagged low at
the person's gate stays flagged when moved down (SOX9, NGFR, LAG3, TCF1), and
likewise up (CD45, CD163, CD68).

Why:
- **8 of the 10 came from rule 2,** where one population is enough. This is
  the pattern section 2 warned of: SOX9 is again blamed by CD45 alone, now
  classed `A` (its calls in CD45's cells sit at SOX9's background).
- **4 rest on one weak item classed `A`:** CD45, CD163, CD68 and CD8a, all
  "high". The item is a coexpressed reference, or a transferred conflict
  below the screen's thresholds, lifted to the counting floor.
- **On real tissue S1 cannot tell a gate too low from a gate set to take dim
  cells.** SOX9 at 58.6 % positive and LAG3 at 11.8 %: their disputed cells
  do sit near their background, and the person's gates are right. On the
  synthetic scenes the populations sit far apart, so the matrix never showed
  this.

**LSP35766A:**
- At v5's gates: all 4 wrong markers flagged, including Ecadherin, which R0
  missed; CD4 not flagged. This passes.
- At v6's gates: CD3E called low (its CD20 conflict classed `A`), CD11b
  called failed. Both bars fail, as they did under R0.

### 10.2 The decision

R1 fails both sets of bars.
- **6.1:** recall 79 % of observable cases, against a bar of 90 %.
- **6.2:**
  - false alarms 10, against a bar of 2, with SOX9 and NGFR among them;
  - two-gate recall 33 %, against a bar of 70 %;
  - both LSP35766A cases at v6's gates.

Under "On fail", VERSION 3 stays and R1's code is deleted (2026-12-02):
- `autogate/attribution.py` and `tests/test_gating_attribution.py` are
  deleted.
- `autogate/screen.py`, `tests/autogate_fixtures.py` and
  `tools/bench_gates/panel_screen.py` are restored to that day's 10:27
  snapshot (61d630d4), taken before R1 was begun. The fixture file is back at
  HEAD, and the bench's `--full` and `--pairs` options went with it.
- The deleted code is in the 10:57 snapshot (82cc35e8, nirmallab/snapshots
  `plexora/ajit`) for as long as the snapshots keep it.

What goes with R1:
- **The classes,** and with them 3.5's destinations: cells to QC, and
  relations to the overlay. Not built.
- **R2 and R3.** The reviewer's dossier was R1's table. Its job, naming the
  side of a conflict, is the step that failed on real tissue. Not run.

### 10.3 The looks against 6.4

**How the pictures were made.** Rendered offline by a scratch script,
`px_1b_render.py`:
- Picture 1 is `screen_check`'s: the whole image with the positives marked,
  above 24 random positives.
- Picture 2 is new: 24 random cells within 0.5 log under the gate.
- Each case is shown at the gate its verdict was given on.
- Two Opus readers per look, each reading all 7 cases in its own order. The
  `screen_check` look was read on picture 1 alone, with its own question and
  answers (no "too high").

| marker (verdict) | revised look, readers 1 / 2 | `screen_check` look, readers 1 / 2 |
|---|---|---|
| Ecadherin (too low) | usable / usable | too low / too low |
| CD11c (too low) | too low / too low | too low / too low |
| panCK (failed) | too low / failed | failed / failed |
| CD19 (failed) | failed / failed | failed / failed |
| CD4 (right) | too low / too low | usable / usable |
| CD3E (right) | failed / too low | too low / too low |
| CD11b (too high) | too low / too low | too low / too low |

**The readers were not blind on 5 of the 7.**
- Subagents load the session's memory index. One line of it named the
  person's verdicts on Ecadherin, panCK, CD19, CD11c and CD4, and all four
  readers said so.
- The `screen_check` readers matched that line on all 5. The revised look's
  readers departed from it on CD4 and Ecadherin, after seeing picture 2.
- The Phase 2 readers of 2026-12-01 were blind: their copy of the index
  predates the line, which their transcripts confirm.

**Only CD3E and CD11b are clean, and all 8 reads of them are wrong.** That
alone fails both looks:
- "too low" is said of CD3E;
- CD11b is never called too high or usable.

The revised look also says "too low" of CD4 in both reads.

Under "On fail":
- There is no look for markers with no partner; 3.4's look is not built.
- The `screen_check` look fails 6.4 too. Every clean read of a gate that was
  not too low has said "too low": CD4 in Phase 2, CD3E and CD11b live in
  Phase 4 and again here.

### 10.4 What this leaves open

v6's screen finds suspects, and the `screen_check` look decides whether to
reopen them.
- The look has said "too low" of every gate shown to it that was not too low.
- Both of the screen's live reopenings were wrong.

As built, v6 reopens right gates. It stays opt-in, uncommitted and off by
default. Choosing among these is the person's decision:
- **v6 without the look:** the screen's suspects go to the review list with
  their evidence, and no gate is reopened by them.
- **A different look:** it needs truth beyond LSP35766A to be tested, and the
  third image is still unanswered.
- **Drop v6.**

The person wants the step after a flag to stay automated (2026-12-02).
Re-gating the same way does not help: in the four stored lsp11385 runs the
errors repeat (CD4 about 7.0 against 6.58 in every run; the median of two runs
has MAE 0.21 against 0.23 for one). So the next try is a choice between two
gates instead of a yes/no on one.

### 10.5 Gate against gate: pilot (LSP35766A only)

**The idea:**
- The engine shows the current gate and a neighbouring one side by side, in
  random order.
- The reader picks the gate whose positives better match the cells that carry
  their own stain.
- The gate moves only when the alternative wins.

**What it tests.** The person's question: must both gates be shown on the
same tissue, so the glow is the same?
- Arm **S:** the same 4 fields under both gates.
- Arm **D:** 4 different fields per gate.
- Otherwise identical in both arms: fields of 80 µm, each centred on a random
  cell the two gates call differently, and no gate values drawn.
- Readers: headless `claude -p` on Opus from a folder with no project memory,
  2 per case. Scripts in the session scratchpad: `px_pick_render.py`,
  `px_pick_readers.py`, `px_pick_score.py`.

**Cases.** lsp11385's 66 cases (the person's gates ±0.5) could not be
rendered: its 66.7 GB image is not on this machine. That left LSP35766A's 7:
- CD3E 5.12 against 5.62 and against 4.62, where 5.12 is right;
- CD4 7.24 against 7.74 and against 6.74, where 7.24 is right;
- CD11b 5.23 against 5.43, where 5.23 is right;
- Ecadherin 5.47 against 4.97, and CD11c 5.71 against 5.21: the higher gate
  is right by direction only, since a +0.5 move may overshoot.

| | same place (S) | different places (D) |
|---|---|---|
| the two readers agreed | 7 of 7 | 7 of 7 |
| agreed and right, all cases | 6 of 7 | 5 of 7 |
| agreed and right, the 5 firm verdicts | **5 of 5** | 3 of 5 |
| a right gate lost to its alternative (CD3E, CD4) | 0 of 4 | 2 of 4 (CD3E to 5.62, CD4 to 6.74) |

**Reading the results:**
- **S's one miss is CD11c,** where the truth is soft. Both readers preferred
  5.21: they said 5.71 leaves clearly stained cells uncalled, while 5.21
  over-calls hazy epithelium in one row. The right gate may lie between the
  two.
- **Unlike the yes/no look, the same-place choice kept CD3E at 5.12 against
  both alternatives, and preferred CD11b's 5.23.**
- **In D the readers judged each side's fields on their own,** and different
  fields carry different haze. Same place is what made the choice reliable
  here.
- **Seven cases on one image is a pilot, not a pass.** The bars (80 % agreed
  and right; a right gate moved in 5 % or less) need the lsp11385 image or
  another image with the person's gates.

### 10.6 Gate against gate on lsp11385 (64 cases)

**Setup.** The person put the image back. The registered mask pyramid is
missing, so outlines were drawn from `cell.ome.tif`: its labels match the
table's ids. Each field uses the engine's own calibrated display window (the
gating looks'). Two cases were not scored, because a 0.5 move changes under
10 % of the positives: Ecad up and HLAABCL down.

| | same place (S) | different places (D) | bar |
|---|---|---|---|
| reads right | 96 of 128 | 94 of 128 | |
| readers agreed | 60 of 64 | 54 of 64 | |
| agreed and right | 46 of 60 (77 %) | 42 of 54 (78 %) | 80 % |
| alternative 0.5 **below** the person's gate: the person's gate kept | 29 of 30 agreed | 29 of 29 | |
| alternative 0.5 **above** the person's gate: the person's gate kept | 17 of 30 agreed | 13 of 25 | |
| a right gate moved | 14 of 64 (22 %) | 12 of 64 | 5 % or less |

**It fails the bars,** and the failure is one-sided.
- The readers almost never move a right gate down, and always prefer the
  right gate to one 0.5 below it.
- Offered a gate 0.5 above the person's, they took it in 13 of 30 cases: SOX9,
  TIM3, SMA, LAG3, CD11c, GZMB, CD16, CD4, CXCL10, MART1, CD8a, NGFR and b2m.
- Their reasons are all one kind: the cells only the person's gate calls
  positive "carry no visible stain", they are "grey nuclei in faint haze".
- At the calibrated window those cells sit near black; for example CXCL10's
  gate is 340 in a window of 153–1943.
- This matches section 5 of GATING_ENGINE_V2.md: a brighter display window
  helped lsp and hurt IMC and CODEX-LN. Whether the person counts dim cells
  the display does not show, or the window hides real dim stain, is not
  settled.

**Same place against different places:**
- On lsp11385, whose background is even, they do equally well: 77 % and 78 %.
- On LSP35766A, whose background varies by area, same place was better: 5 of
  5 against 3 of 5 (10.5).
- So same place is needed where the background varies, and costs nothing
  elsewhere.

**Regional background, two checks (the person's idea, 2026-12-02):**
- **lsp11385, the 16 markers the stored runs gated:** how much the haze
  varies between 400 µm tiles does not predict the base gates' error
  (Spearman about 0). The biggest errors, CD8a, CD4, Ecad, PDL1 and CD3e, are
  on markers with even backgrounds. Six markers do have haze reaching the
  gate in 80 % or more of the tissue (SOX9, NGFR, b2m, HLAABCL, PCNAL, TCF1),
  and three of them are the screen's usual false alarms.
- **LSP35766A, the v5 run's own per-cell calls:**
  - At the same value, the readers' own-stain rate differs between hazy and
    clean areas for 10 of 14 measurable markers, in both directions.
  - Higher in hazy areas: CD4, aSMA, CD3E, CD20.
  - Lower in hazy areas: CD11c, CD8a, CD31, panCK.
  - Haze here is the marker's level in clear cells of its exclusive partners,
    which is confounded with where the marker's own positives cluster.
  - Conclusion: one image-wide gate is built from answers that disagree by
    area. That supports reading per area; it does not prove the haze is what
    misleads the readers.

### 10.7 Local background removed before the reader (the person's idea, 2026-12-02)

**The question.** Do the readers stop drifting up (10.6) when the picture shows
dim stain plainly and the local haze is taken away?

**Two new same-place arms.** They use the same fields, sides and batches as S,
so every case is paired with S. Script: `px_bg_render.py` in the session
scratchpad.
- **W, the display alone:**
  - linear;
  - black at the calibration's black, white at twice the upper candidate
    gate's distance above black, so the upper gate shows at half brightness;
  - nuclei dimmed.
- **R, W after a rolling ball with a dynamic radius:**
  - The radius comes from the cell table, not the pixels (the person's
    suggestion). Cells above the marker's calibrated noise ceiling
    (`noise_p99`, no candidate gate involved) are drawn as discs one cell
    wide.
  - The radius is 1.5 times the half-width of the widest stained patch near
    the field, within 12–100 µm. It is 100 µm where most cells are stained.
  - Only the field's floor's difference from the image's typical floor (the
    same ball at 15 random cells) is taken away. A field with ordinary haze
    looks exactly as in W.
  - The floor never goes below the calibration's black, which guards against
    glass beside the tissue.
- **Why centroids, not the DNA channel:** DNA density says where cells are
  packed, not which cells carry the marker. The ball must be wider than the
  marker's stained patches, so it needs the marker's per-cell values.

**Bars, fixed before any read:** the same as 10.6.
- Agreed and right: 80 % or more.
- A right gate moved: 5 % or less.

**Also reported:**
- the up cases kept (S: 17 of 30);
- the down cases kept (S: 29 of 30);
- CD4 case 035 (the person: B, 6.58, is right).

**Design steps taken on probes, before any read:**
- A pixel-threshold radius stuck at 12 µm: nothing crossed half the titre.
- A noise-based white point (background + 8 × noise) saturated LSP35766A,
  whose gates sit far above its noise ceiling. It was replaced by the
  gate-relative white point.
- Lining R up with the image-wide background brightened every field, because
  the ball's floor sits below the mean haze. It was replaced by the
  typical-floor difference.

**Results.** Blind headless Opus readers, two per batch, run from clean
folders. Every case is paired with S.

| | S | W | R | bar |
|---|---|---|---|---|
| lsp11385, agreed and right | 46 of 60 (77 %) | 41 of 54 (76 %) | 41 of 55 (75 %) | 80 % |
| lsp11385, a right gate moved | 14 of 64 (22 %) | 13 (20 %) | 14 (22 %) | 5 % |
| alternative 0.5 above: moved / kept / split | 13 / 17 / 2 | 7 / 21 / 4 | 8 / 20 / 4 | |
| alternative 0.5 below: moved / kept / split | 1 / 29 / 2 | 6 / 20 / 6 | 6 / 21 / 5 | |
| reads that picked the lower gate | 40 of 127 | 64 of 128 | 61 of 128 | |
| LSP35766A, agreed and right (7 cases) | 6 | 4 | 5 | |

**All three fail the bars.** The brighter display trades one bias for the
other.
- Gates 0.5 higher than the person's are taken less often.
- CD4 case 035 is now right in W and R (the person: 6.58).
- Gates 0.5 lower are now taken in 6 cases, against 1 in S: b2m, CD163,
  TubbIII, PCNA, CD3e and CD20.
- On LSP35766A, W moved CD4 too low and CD11b too high. R put CD11b back.

**The readers' reasons follow the window.** Under W, cells below the person's
gate carry "clear yellow fill". Under S, the same kind of cells carried "no
visible stain". The display window, not the background, decides what looks
stained.

**The rolling ball is a small effect on these two images:**
- It removes a median under 1 % of the display; the 90th percentile is about
  7 %, the largest 30 %.
- Radii chosen: 12 µm in 175 of 284 fields, 96 µm in 55, between in 54.
- R against W: lsp11385 41 against 41; LSP35766A 5 against 4 (CD11b).
- **The ball on DNA too:** no measurable change (pixel change against R: 0 on
  lsp11385, at most 2.7 of 255 on LSP35766A). The DNA floor never rises
  above the DNA display's black.

**Moved in all three arms, whatever the display.** The readers disagree with
the person's gate here however it is drawn, so these are candidates for the
person to look at:
- TIM3, GZMB, CXCL10, MART1 and CD8a: a gate 0.5 higher was taken;
- CD20: a gate 0.5 lower was taken.

**Decision.** Neither display nor background removal is adopted: the code is
scratch only (`px_bg_render.py`, `px_bg_paired.py`, `px_bg_demo.py`), so
there is nothing in the package to delete. Numbers are in
GATING_ENGINE_V2.md section 5.

### 10.8 A brighter display that does not exaggerate noise (Q)

**The person's rule (2026-12-02):** a brighter display must not exaggerate
noise. W broke it in two ways:
- **Black below the background.** Ordinary background showed at a median
  9 % brightness, up to 28 %.
- **Noise lit up.** The negatives' speckle showed at a median 27 %, and
  saturated for HLA, PCNA, TCF1, SOX9, Ecad and b2m.

**The Q arm.** It uses the same fields, sides and batches as S, W and R.
- Speckle is taken out with a median filter about 1 µm wide.
- The local floor's excess is taken out, as in R.
- Black sits at the negatives' own background, never below it. The
  negatives are 30 cells of the table's p30–p50 band, as the calibration
  picks them.
- White is the larger of two points: twice the upper gate's distance above
  that background, and the point where the negatives' filtered speckle p99
  shows at 15 %. So noise never shows brighter than 15 %.
- Where the two gates differ by less than the noise, both look dark. The
  picture does not stretch them into view.

**Bars, fixed before any read:** the same as 10.6 and 10.7.
- Agreed and right: 80 % or more.
- A right gate moved: 5 % or less.

**Also reported:**
- the up and down cases;
- CD4 case 035;
- the six moved in all of S, W and R.

**Results (Q).**

| | S | W | R | Q | bar |
|---|---|---|---|---|---|
| lsp11385, agreed and right | 46 of 60 (77 %) | 41 of 54 (76 %) | 41 of 55 (75 %) | 41 of 55 (75 %) | 80 % |
| lsp11385, a right gate moved | 14 (22 %) | 13 (20 %) | 14 (22 %) | 14 (22 %) | 5 % |
| alternative above: moved / kept / split | 13 / 17 / 2 | 7 / 21 / 4 | 8 / 20 / 4 | 9 / 20 / 3 | |
| alternative below: moved / kept / split | 1 / 29 / 2 | 6 / 20 / 6 | 6 / 21 / 5 | 5 / 21 / 6 | |
| LSP35766A, agreed and right (7) | 6 | 4 | 5 | 5 | |

**Q fails the bars like every other display.** It moves errors around rather
than removing them.
- Right under Q, wrong under S: SMA, LAG3, CD11c, CD4 and NGFR.
- Wrong under Q, right under S: PDL1, PD1 and PCNA.
- Pooling all eight reads per case (S, W, R and Q) gives 47 of 59 decided
  cases right (80 %), with the person's gate moved in 12 of 64 (19 %).

**Moved under all four displays:** TIM3, GZMB, CXCL10, MART1 and CD8a (a gate
0.5 higher taken) and CD20 (a gate 0.5 lower taken).
- The person's hand gates are compromises across regions (section 8, and
  their CD4 and NGFR calls).
- So these six are either reader blind spots or places where the hand gate
  is not right in these fields. Only the person's verdict can tell which.

**Tried after Q, on probes only (not read):**
- **The compartment background (C):** the marker's level in nuclear cores
  for membrane and cytoplasmic markers, in a ring just outside nuclei for
  nuclear ones. Alone it erased CD4's weak positives, because bright
  membrane blurs into small lymphocyte nuclei (90–117 % of the display
  removed in dense fields). Combined with the ball (only haze both see,
  never added back), CD4 keeps its weak positives and hazy fields lose
  12–13 %.
- **A per-marker tone curve (Z):** pinned at background 0, the negatives'
  speckle at 12 % at most, the upper gate 45 %, the median positive 62 % and
  the titre 88 %. It shows bright structure and dim nuclear fills. But
  pinning a candidate gate makes the curve steep just above that gate, which
  favours the higher gate; a curve pinned only to the distribution drifts
  back toward S.

### 10.9 Blind reads of C and Z (the person asked, 2026-12-02)

**The arms, read as shown to the person (bars unchanged: 80 % agreed and
right, 5 % or less moved):**
- **C:** Q's display; the haze removed is the smaller of the ball's and the
  compartment's estimates, never below zero.
- **Z:** C on the per-marker tone curve, with the upper candidate gate as one
  of its anchors. That anchor is a known risk: it may favour the higher gate.

**Where the script is kept:** the script as run is
`px_bg_render_cz_frozen.py` in the session scratchpad.

**The person's view before any read:** C shows more detail than Z, though
that may not matter to an AI reader. CD11b still looks hazy in both.

**While C and Z were being read: why CD11b still looked hazy.** Probes only,
not read.
- **K, a leak-corrected compartment background:**
  - Per 8 µm tile, haze = (core − κ·body) / (1 − κ). κ is the share of a
    cell's own stain that blur carries into the place it cannot be. It is
    measured per marker at 30 random places, as the 25th percentile over
    bright tiles: 0.35–0.40 on LSP35766A, 0.11–0.22 on lsp11385.
  - Alone, it still removed 29–77 % of the display in CD4's dense T-cell
    fields, because small lymphocyte nuclei leak more than one κ allows.
  - A 64 µm grey opening of the tile map fixes that: leak is patchy, haze
    is broad. CD4 then loses at most 1.4 %; CD11b's hazy field loses 15.5 %
    (C 12 %, ball 10 %).
- **Most of CD11b's remaining fog is the nuclear layer, not marker
  background.**
  - LSP35766A's DNA draws bright grey under faint yellow.
  - Normalising the nuclei per image (typical nucleus at 22 % grey, ceiling
    40 %) makes CD11b's positive cells stand out.
  - CD4 is unchanged, its nuclei already dim.

### 10.10 Blind reads of K with normalised nuclei (the person asked, 2026-12-02)

**The arm, read once:**
- Q's display (speckle filtered; black at the negatives' background; their
  speckle at most 15 %; white at twice the upper gate's distance above it).
- The leak-corrected compartment background, with the 64 µm opening; only
  excess haze is taken away, never added.
- Nuclei normalised per image: typical nucleus 22 % grey, ceiling 40 %.

**Bars, unchanged:** 80 % agreed and right; 5 % or less moved.

**Where the script is kept:** the script as run is
`px_bg_render_k_frozen.py` in the session scratchpad.

**Results (C and Z, section 10.9).**

| | S | Q | C | Z | bar |
|---|---|---|---|---|---|
| lsp11385, agreed and right | 46 of 60 (77 %) | 41 of 55 (75 %) | 43 of 58 (74 %) | 42 of 57 (74 %) | 80 % |
| lsp11385, a right gate moved | 14 (22 %) | 14 (22 %) | 15 (23 %) | 15 (23 %) | 5 % |
| alternative above: moved / kept / split | 13 / 17 / 2 | 9 / 20 / 3 | 8 / 21 / 3 | 9 / 19 / 4 | |
| alternative below: moved / kept / split | 1 / 29 / 2 | 5 / 21 / 6 | 7 / 22 / 3 | 6 / 23 / 3 | |
| LSP35766A, agreed and right (7) | 6 | 5 | 5 | 5 | |

**Both fail, at the same level as every display before them.**

**Results (K with normalised nuclei, section 10.10).**
- **lsp11385:** 43 of 57 agreed picks right (75 %); right gate moved 14 of 64
  (22 %).
  - Alternative above: moved 8, kept 20, split 4.
  - Alternative below: moved 6, kept 23, split 3.
- **LSP35766A:** 5 of 7. Like every display after S, K moves CD4 to 6.74;
  CD11b is kept.
- **It fails, at the level of every display before it.**

**Seven displays in all (S, W, R, Q, C, Z, K):**
- Every one lands at 74–77 % agreed and right, with 20–23 % moved.
- Pooling all 14 reads per case gives 45 right, 16 moved and 3 tied.
- **Moved under all seven:** CD8a (6.32 to 6.82), GZMB (5.85 to 6.35) and
  CD20 (6.57 to 6.07).
- **Display-sensitive cases** (reads split 30–70 % across displays): PD1,
  CD163, SMA (both), CD103, HLA, CD4, CD20, CTLA4 and NGFR.
- **Conclusion:** the picture is not what limits the readers. Display
  choices move about ten ambiguous cases one way or the other.

**Post hoc, not pre-registered: two displays must agree.**
- S biases readers toward the higher gate; the bright, noise-safe displays
  bias them toward the lower one. Deciding only when both readers agree
  under both displays cancels part of that.

| rule | lsp11385 cases decided | right | right gate moved |
|---|---|---|---|
| S alone | 60 of 64 | 77 % | 22 % |
| S and K agree | 45 | 84 % | 11 % |
| S and Q agree | 44 | 80 % | 14 % |
| S, W, Q and K agree | 36 | 86 % | 8 % |

- On LSP35766A this rule keeps 5–6 of 7 decided, with 1 right gate moved
  (CD11c, direction-only truth).
- It passes the 80 % bar but not the 5 % moved bar. It needs a fresh image to
  test it honestly, since it was found on these data.

### 10.11 Pre-registered before any read (2026-12-02): single-cell crops on CD8a, and a fresh test of the two-display rule

**A. Single-cell crops (the person's idea).**
- **Case:** lsp11385 CD8a. The person's gate is 6.32 (log1p); readers chose
  6.82 under all seven displays.
- **Cells:** 12 per stratum, spread out:
  - bulk negatives (5.32–5.82);
  - near negatives (5.82–6.32);
  - the disputed band (6.32–6.82);
  - near positives (6.82–7.32);
  - clear positives (7.52 and above).
- **Tiles:** each is a 16 µm crop at the engine's display (S), shown plain and
  with the cell outlined in cyan. All tiles share one brightness scale.
- **Sheets:** 3 sheets of 20, with each stratum spread evenly over the sheets.
- **Reads:** two tile layouts, two blind Opus readers each. Each reader lists
  every tile whose outlined cell carries its own CD8a stain.
- **Measure:** the cut the calls imply, where a logistic fit of "expressing"
  against log1p value crosses 50 %, over all four reads.
- **The idea works on CD8a if all three hold:**
  - the cut lies nearer 6.32 than 6.82 (below 6.57);
  - clear positives are called expressing in at least 80 % of reads;
  - bulk negatives are called expressing in at most 10 % of reads.

**B. Fresh test of the two-display rule (10.10).**
- **Cases:** the same 64 lsp11385 cases (the person's gates ±0.5) and the 7
  LSP35766A cases.
- **Fresh draw:** new random fields and new A/B sides, from a new seed.
- **Displays and reads:** S and K (as run in 10.10); two readers per batch per
  display; prompts as before.
- **Rule:** a case is decided only when all four reads pick the same gate.
- **Replication bar:** under the rule, right gates moved is at most 0.6 × the
  moved count under S alone on the same draw, and at least 80 % of decided
  cases are right.
- **Release bar (unchanged):** at most 5 % moved.
- **Prediction from the found data:** 84 % right, 11 % moved.

**Results A (single-cell crops, CD8a):**
- **Reads:** four blind reads, every tile answered.
- **Share called expressing, by stratum:**

| cells (log1p) | called expressing |
|---|---|
| bulk negatives 5.32–5.82 | 0 % |
| near negatives 5.82–6.32 | 5 % |
| disputed band 6.32–6.82 | 52 % |
| near positives 6.82–7.32 | 58 % |
| clear positives ≥ 7.52 | 92 % |

- **Logistic cut:** 6.82, against the person's 6.32. The pre-registered first
  criterion fails. The other two pass: 92 % and 0 %.
- **The shape the cut misses:** the curve is not logistic. The one big step is
  at the person's 6.32, from 5 % to 52 %. The band reads like the near
  positives (52 % against 58 %), not like the near negatives. So the readers'
  own cell calls do not support 6.82 either. Moving the gate there drops cells
  that read as positive as the ones it keeps.
- **Spill pattern (post hoc):** within 6.32–7.32 the readers reject cells next
  to a brighter CD8a cell.
  - Cells called not expressing: the brightest neighbour within 12 µm has a
    median of 7.21 (n = 7).
  - Cells called expressing: median 6.72 (n = 10).
  - Correlation of reads with the neighbour's value: −0.34. With the cell's
    own value: +0.32.
  - The four lowest-read band cells all touch a cell at 7.05 or above.
  - The readers' "how" says this outright: yellow on a border shared with a
    bright neighbour counts as the neighbour's.
- **Reading (not yet confirmed):** the readers' gate-level pick of 6.82 is an
  attempt to drop spill-adjacent cells. That is a per-cell matter, for QC or
  segmentation, not one a gate can fix. A higher gate still keeps
  spill-adjacent cells above 6.82 and loses isolated real positives below it.
  Some rejected tiles also show outlines that miss the stained cell, which is a
  segmentation issue.
- **Open:** whether the rejected cells are spill or real clustered CD8 T
  cells. That is the person's call; a blind 24-cell sheet was sent to them
  (key in scratchpad cd8_verdict_24_key.json).

**The person's verdicts on the 24 cells between 6.32 and 7.32 (2026-12-02):**
- **Calls:** 13 real, 1 maybe and 10 not. The record is in scratchpad
  cd8_verdict_24_person.json.
- **Readers against the person:** they agree on 9 of 23 firm cells, worse
  than a coin.
  - The readers rejected 7 of the person's 13 real cells.
  - They accepted 7 of the 10 cells the person rejects.
- **The spill rule is backwards here.** The person's real cells sit next to
  brighter CD8a cells than the cells they reject: brightest neighbour median
  7.18 against 6.72. Touching CD8 T cells in a cluster are real cells, not
  spill.
- **The band against the alternative, by the person's calls:**
  - the disputed band 6.32–6.82 is 6 of 12 real;
  - 6.82–7.32 is 7.5 of 12 real.
  - The band looks like the cells above 6.82, so 6.32 is where real cells
    start. But about half the cells in 6.32–7.3 are not real by eye, and no
    single gate separates them. Per cell, 6.32 and 6.82 make about the same
    number of errors in the band: n = 12 each, so wide error bars.
- **Conclusions:**
  - On CD8a the readers' failure is at the cell level, not in the display or
    the format. A per-cell look by these readers would not fix it.
  - A prompt that stops treating a shared bright border as spill could be
    tested. It must be scored on cells the person has not already judged.

**Results B (fresh draw of the two-display rule, seed 7).**

| rule | lsp11385 cases decided | right | right gate moved |
|---|---|---|---|
| S alone | 60 of 64 | 77 % | 14 (22 %) |
| K alone | 60 | 75 % | 15 (23 %) |
| S and K agree | 49 | 39 of 49 = 79.6 % | 10 (16 %) |

- **LSP35766A:** S 7 of 7; K 6 of 7 (moved CD4); S and K agree on 6 of 6
  decided, 0 moved.
- **Verdict: fails.**
  - Moved: 10, against the bar of at most 0.6 × 14 = 8.4.
  - Right: 79.6 %, against at least 80 %.
  - The found data's 11 % was partly luck. The rule decides fewer cases and
    removes some errors, but not enough.
- **Why the floor:** half of the errors repeat across the two draws.
  - Under S, 7 of the 14 moved cases moved in both: SOX9, GZMB, CD16, CXCL10,
    MART1, NGFR and b2m.
  - Under K, 8 of 15 did: PDL1, SOX9, PD1, GZMB, CD16, HLA, PCNA and b2m.
  - Per-case outcomes under S were the same in both draws for 44 of 64 cases.
  - The other half depends on which fields were drawn. CD8a at 6.32 against
    6.82 moved under every display on the first draw, and was kept under S and
    K on this one.
- **What it means:** voting over displays or over more fields can remove the
  field-dependent half. It cannot remove the systematic half, about 7 of 64
  (11 %), where the readers consistently prefer the other gate. Most likely no
  vote reaches the 5 % bar. The systematic cases are marker-level
  disagreements between the readers and the person, as CD8a's cell reads
  showed (section A).

### 10.12 Pre-registered before any read (2026-12-02): a prompt that does not call contact spill (P2)

**The change, and nothing else.** In the gate-vs-gate prompt, this sentence:

> The better gate outlines the cells whose own membrane or cytoplasm is
> stained, and leaves out unstained cells, haze, and light spilling from a
> bright neighbour.

is replaced by:

> The better gate outlines the cells whose own membrane or cytoplasm is
> stained, and leaves out unstained cells and haze. Cells of one type often lie
> packed together (T cells in a cluster, tumour cells in a nest). Where stained
> cells touch, stain on the shared border belongs to both, and a dimmer cell
> beside a bright one is still stained if the stain follows its own outline.
> Call it light spilling from a neighbour only when it fades away from the
> bright cell and does not follow this cell's own outline.

The single-cell prompt gets the same change.

**Primary test: held out.**
- **Pictures:** both draws' S pictures, the first draw and the fresh draw from
  seed 7. That is lsp11385's 64 cases twice and LSP35766A's 7 twice.
- **Reads:** two readers per batch, the same batches, paired against the old
  prompt's reads of the same pictures.
- **CD8a:** its 2 cases per draw are reported separately, since P2 came from
  it. The bars use the other 62 cases per draw, 124 in all.
- **Bars, on those 124:**
  - agreed-right at least 80 %;
  - right gates moved at most 5 % (the release bar);
  - improvement: moved under P2 at most 0.6 × moved under the old prompt.
- **Also reported:** the moves split into alternative below against above.
  The risk is that P2 trades high-gate moves for low-gate ones.

**Secondary test: in sample.**
- The CD8a cell sheets, four reads, scored against the person's 23 firm calls.
  The old prompt agreed on 9 of 23.

**Results (P2):**

| lsp11385, 124 held-out case reads (2 draws, CD8a apart) | agreed-right | right gate moved | split | moved, alt below | moved, alt above |
|---|---|---|---|---|---|
| old prompt | 89 of 116 (76.7 %) | 27 (21.8 %) | 8 | 3 | 24 |
| P2 | 85 of 110 (77.3 %) | 25 (20.2 %) | 14 | 8 | 17 |

- **Verdict: fails all three bars.** The improvement bar allowed at most
  0.6 × 27 = 16 moves; P2 made 25.
- **It trades high-gate moves for low-gate ones**, the risk named in advance:
  above went from 24 to 17, below from 3 to 8.
  - Of the old prompt's 27 moves, 18 still move under P2, 8 become splits and
    1 is kept.
  - Seven new moves appear, among them PD1, CD103, CD163, PDL1 and CD3e.
- **CD8a:** unchanged. The first draw's 6.32 against 6.82 still moves; the
  second draw's is still kept.
- **LSP35766A:** 13 of 14 against 12 of 13. One case moved in both; CD4 on
  the second draw becomes a split.
- **CD8a cells (in sample):** P2 agrees with the person on 11 of 23. It now
  calls 21 of the 23 cells expressing: 11 real and 10 not. Old prompt: 9 of 23.
  - **The readers cannot separate the person's real and not-real cells in the
    mixed zone under either prompt.** The old prompt rejected by contact; P2
    accepts by contact.
- **Conclusion:** nine approaches (seven displays, the vote over two of them,
  and two prompts) all land at 75–77 % with about 20 % moved. The limit is
  what the readers count as stain in the mixed zone, not the picture, the
  format or the wording.
- **Code:** scratch only (px_pick_readers_p2.py, px_cell_readers_p2.py).
  Nothing in the repository to delete.

### 10.13 Pre-registered before any read (2026-12-02): prompt variants, and the person's labelled cells as examples (CD8a)

**A. Prompt variants on the CD8a cell sheets.**
- **The variants:**
  - **V3, pattern not brightness:** expressing when yellow follows the cell's
    own rim (ring, crescent, cap, dots), even if dim; not expressing for even
    haze, yellow only outside the outline, or a fragment of a larger stained
    cell.
  - **V4, cell type:** CD8a sits as a thin rim on small round lymphocytes; a
    large or irregular cell filled with even yellow does not count.
  - **V5, describe first:** the old question, but the reader first notes where
    the yellow is and its pattern, tile by tile.
  - **V6:** V3 and V5 together.
- **These are in sample.** V3 and V4 were written after looking at the
  person's 23 calls.
- **Reads:** the same 60-tile sheets; 2 layouts × 2 readers per variant.
- **Bar to go on:** at least 16 of 23 agreement with the person, bulk
  negatives at most 10 % expressing, and clear positives at least 80 %.
- **Baselines:** old prompt 9, P2 11, always-yes 13.
- **Only the best variant that passes goes to the held-out test.** That is the
  gate-vs-gate reads on both draws' S pictures: 124 lsp11385 case reads
  without CD8a, plus LSP35766A. Its bars are those of 10.12: moved at most 16
  (0.6 × 27), agreed-right at least 80 %, and the release bar of at most 5 %
  moved.

**B. The person's labelled cells as examples (cross-validated).**
- **The labelled set:** the 23 firm calls (13 real, 10 not; tile 5, "maybe",
  left out).
- **Folds:** four folds of 6, 6, 6 and 5, stratified by label.
- **In each fold:**
  - Picture 1 shows the other cells, each tagged EXPRESSING or NOT EXPRESSING
    by an expert.
  - Picture 2 shows the held-out cells, numbered.
  - Two readers judge them by the expert's standard.
- **Every cell is scored by readers who did not see its label.**
- **Bar:** at least 18 of 23 agreement with the person (78 %), against 9, 11
  and 13.
- **Also reported, with no bar:** CD8a's four gate-vs-gate pictures (two draws,
  alternative above and below), read with all 23 labelled cells as examples.
  The fields hold none of the labelled cells.

**Results (10.13).**

**A. Prompt variants**, scored in sample against the person's 23 calls (pass
mark 16):

| prompt | agree | bulk negatives | near negatives | band | near positives | clear positives |
|---|---|---|---|---|---|---|
| old | 9 | 0 % | 5 % | 52 % | 58 % | 92 % |
| P2 | 11 | 0 | 6 | 69 | 79 | 96 |
| V3, pattern | 9 | 0 | 9 | 57 | 51 | 90 |
| V4, cell type | 7 | 0 | 0 | 28 | 26 | 75 |
| V5, describe first | 10 | 0 | 5 | 56 | 57 | 90 |
| V6, V3 and V5 | 9 | 0 | 10 | 53 | 47 | 88 |

- None reaches 16, so none goes to the held-out gate-vs-gate test, as
  registered.
- Every prompt moves the overall level of yes and no, from strict (V4) to
  generous (P2). None sorts the person's real cells from their rejects.

**B. Labelled examples, cross-validated:**
- **Result: 11 of 23** (bar 18): yes and real 9, yes and not 8, no and real 4,
  both no 2. The two reader slots got 11 of 22 and 6 of 20 firm calls right.
  It fails.
- **What readers inferred from the examples:** asked to state the expert's
  standard, all eight reads named their own prior. Yellow that "belongs to a
  neighbouring cell" is not expressing, which is the rule the person's labels
  contradict. Dim rings and diffuse haze were also excluded. The examples did
  not move the readers off it.
- **Gate level, with all 23 labelled cells as examples:** identical to without.
  - The first draw's 6.32 against 6.82 still moves, in both reads.
  - The other three are kept.
- **Open, which could not be measured here:** the person's own repeatability.
  The readers agree with each other: their stratum rates match within a few
  points. The person has not been asked the same cells twice. If the person's
  repeat agreement is low, no reader can be expected to pass 18 of 23. A
  reshuffled, rotated repeat sheet is ready (scratchpad cd8_retest_24.png).

### 10.14 Pre-registered before any read (2026-12-02): haze taken out of every look, and the contact rule in the engine's own wording

**The person's question:** would our background removal, applied to every
picture the engine's readers see, and "contact is not spill" in the engine's
own prompt, help the engine?

**Built in worktree C:\pxlookbg (branch exp/look-background), off unless
switched on:**
- **`PLEXORA_LOOK_BACKGROUND=1`**, in `agent/evidence/look_background.py`,
  hooked into `source_image.composite` and `crops._read_plane_crops`.
  - Per marker channel, once per image, a haze map at about 5 µm a pixel.
  - The haze is the lower of two estimates: a 100 µm opening of the smoothed
    channel, and the channel's 10th percentile over 200 µm blocks.
  - Only haze above the image's typical floor in tissue is removed. Display
    windows are unchanged.
  - A 1 µm median smooths speckle. Nuclear channels are left alone.
- **`PLEXORA_GATING_CONTACT_RULE=1`:** the `panel` reading-guide sentence, the
  `not_own_stain` and `neighbour_only` descriptions, and the `absence` entry
  are replaced. Stain on a border shared with a stained neighbour belongs to
  both cells. It is the neighbour's only when it fades away from the bright
  cell and does not follow this cell's outline.

**How far the haze removal reaches on LSP35766A:** removed haze is more than
5 % of the display span for these shares of cells within 0.3 of the gate:

| marker | share of cells |
|---|---|
| CD19 | 38 % |
| CD11c | 27 % |
| CD11b | 18 % |
| panCK | 18 % |
| CD3E, CD4, Ecadherin | at most 2 % |

So the background arm can only move the first four.

**Test.**
- **Sessions:** v5, propose mode (nothing written), on LSP35766A's seven
  markers with the person's verdicts.
- **Session options:** `reading=every_packet`, `evidence=full`,
  `sheets=full`, `reuse_answers=false`, `on_limit=stop`.
- **Readers:** every packet goes to a fresh blind Opus reader (headless, Read
  only, clean folder), four lanes per arm.
- **Arms:**
  - B0 (both off), and B0b, a repeat of B0 to show run-to-run spread;
  - C (contact only);
  - G (haze only);
  - CG (both).

**What counts as right**, per the person's verdicts:

| marker | right if the session ends |
|---|---|
| CD3E | 4.87–5.37 (verdict 5.12) |
| CD4 | 6.99–7.49 (verdict 7.24) |
| CD11b | 5.05–5.40 (5.43 slightly high; about 5.25) |
| Ecadherin | at 5.22 or above (4.97 too low) |
| CD11c | at 5.46 or above (5.21 too low) |
| panCK | closed as a failed or absent stain, no positives |
| CD19 | closed as a failed or absent stain, no positives |

**Bar:** CG helps if it gets at least 2 more markers right than both B0 runs,
and turns none of the markers both B0 runs got right wrong. C and G show which
part did it. With one run per arm, a difference of 1 marker is within
run-to-run spread, judged by B0 against B0b.

### 10.14 Results (2026-12-02): fails; neither change touches the markers the engine gets wrong

**Runs.** Five private MCP servers ran the worktree's code, one per arm, on
2026-12-02. Run 3 is the one scored: every arm closed all seven markers, with
no lost connection and no refused answer left standing. It took 33–41 answers
per arm, about 30 of them cell panels.

Runs 1 and 2 were abandoned before scoring, for reasons in the driver, not the
arms:
- one shared MCP connection was dropped;
- a PNG packet of about 900 KB never arrived over HTTP (runs now use webp,
  converted to PNG for the readers).

**Scores**, against the criteria above:

| arm | right | CD3E | CD4 | CD11b | Ecadherin | CD11c | panCK | CD19 |
|---|---|---|---|---|---|---|---|---|
| B0 | 3/7 | **4.98** | **7.08** | **5.23** | 4.81 | 5.38 | 4.61 | 5.90 |
| B0b | 2/7 | **5.12** | **7.08** | 4.95 | 5.19 | 5.21 | 4.61 | 6.05 |
| C | 3/7 | **5.12** | **7.08** | **5.23** | 5.19 | 5.21 | 4.61 | 6.05 |
| G | 2/7 | 5.39 | **7.08** | **5.23** | 5.19 | 5.38 | 4.87 | 5.90 |
| CG | 3/7 | **5.12** | **7.24** | **5.23** | 5.19 | 5.21 | 4.87 | 5.90 |

Bold marks a right gate.

- **CG fails the bar.** It scores 3, B0 scores 3 and B0b scores 2, so CG is not
  2 ahead of both. B0 and B0b differ by one marker (CD11b), the run-to-run
  spread.
- **CD3E, CD4 and CD11b** are right in most arms, the baselines included. G's
  CD3E at 5.39 is spread, not haze removal: the haze map reaches at most 2 % of
  CD3E's near-gate cells.
- **The four markers the engine gets wrong stay wrong in every arm:**
  - Ecadherin stays at 4.81–5.19 and CD11c at 5.21–5.38.
  - No arm closed panCK or CD19 as a failed stain. Both stand at a gate
    (4.61–4.87 and 5.90–6.05).
  - These four are the markers the haze map reaches most (18–38 % of
    near-gate cells, all but Ecadherin). Removing the haze changed none of
    their outcomes.
- **Nearly every marker closed for manual review**, mostly because "most cells
  could not be read" or "the looks allowed were spent".
- **Ecadherin's accepted gate.** In C, G and CG, Ecadherin was accepted at
  5.19 with moderate confidence, after the audit sheet called the first gate
  suspicious and two cell panels followed. CD11c was accepted the same way in
  CG, at 5.21.
  - The record's reason, "the audit sheet row looked suspicious", gave why the
    marker was looked at again, not why it was accepted. That is fixed in
    `engine.finalize`.
  - 5.19 is only 0.03 under the 5.22 cut set above. The person said only that
    4.97 is too low, so 5.19 is not clearly wrong.
  - In G and CG the reads favoured 5.30 (P 0.76–0.81). The leader stayed at
    5.19 because the tie-break rule (`evidence.plateau_leader`) keeps the
    candidate nearest the starting gate within the tolerance. In the v6 run of
    2026-12-02 it went the other way: the leader was 5.30 and the reads
    favoured 5.19. That is run-to-run noise between two candidates 0.11
    apart, so the rule is not changed.
  - Across 67 stored resolved units, the leader differs from the most probable
    candidate in 24. Where a verdict exists, neither choice is right more
    often.
  - CD11c at 5.21 is the person's own "too low" value, and the reads
    themselves favoured it (P 0.62). That is the readers over-calling, not
    the rule.

**What the readers' labels show.** Shares of all cell-panel labels per arm:

| arm | own_stain | uncertain |
|---|---|---|
| B0 | 20 % | 39 % |
| B0b | 19 % | 44 % |
| C | 20 % | 42 % |
| G | 16 % | 39 % |
| CG | 19 % | 39 % |

- **Neither switch changes how readers label cells inside the engine.** The
  share of `own_stain` and of `uncertain` sits within run-to-run spread.
  - The engine's own wording of the contact rule did not reproduce the flip
    that P2 caused on single CD8a crops (10.12). There, readers went from
    rejecting cells by contact to accepting them.
- **Two in five cells are left uncertain in every arm.** That, not the
  picture or the spill rule, is what ends the looks unresolved.

**Decision.** Both switches fail. The worktree's code is deleted (the
worktree and its branch are removed). The scorer, drivers and records stay in
the session scratchpad (`lookbg/`).

Counted with 10.7–10.13, eleven changes to the picture or the wording now
leave the readers where they were. Do not retry either switch on the engine's
looks.

### 10.15 v6 is the screen as flags (the person's choice, 2026-12-02)

Of the options in 10.4, the person chose v6 without the look.

**What v6 now does:**
- After the last close, the screen runs once, as before.
- Each suspect is flagged on its unit as `screen`, giving the direction
  (too low, too high, or the stain may have failed) and the evidence in
  words.
- The flag is the first uncertainty line of the marker's review record. It is
  written into the provenance detail of rows the session wrote, so the viewer
  shows it beside the gate.
- `review_order` lists the suspects first, an accepted gate the screen doubts
  included, then every other review close.
- Nothing is reopened. No gate, state or confidence changes.

**Deleted:** the `screen_check` look, which failed 6.4 in 10.3. That covers
the packet, answer, transition, second-reader entry, task kinds and harness
solo kind, plus `MAX_CHECKS`, `CHECK_CELLS` and `after_check`. The removed
code is kept in the session scratchpad (`v6_screen_check_look.patch`, plus
copies of `screen.py` and `tests/test_gating_screen.py` as they were).

**What the flags have shown:**
- **lsp11385:** 1 of the person's 33 gates flagged (TCF1).
- **LSP35766A at v5's gates:** CD19, CD11c and panCK flagged, all three wrong
  by the person. Ecadherin was missed.
- **The 2026-12-02 v6 run (section 9):** CD3E, called right, and CD11b,
  called slightly high, were flagged too low and failed.
- **Single synthetic 0.5 shifts:** 5 of 66 caught. The screen finds gross
  errors, not small ones.

**Still needed before any release:** a third image with the person's
verdicts.

### 10.16 The classifier layer for the near-gate band: what exists (2026-12-02)

The person asked whether gating's classifier could take over the cells the
readers cannot settle. This is read from the code only; nothing was run.

**What exists:**
- **How the layer decides.** `classifier_run` with a gate runs
  `runs.session_run`, and `gating_session_classifier` does the same in a
  session. The gate calls each cell, and the classifier overrides a call only
  when confident (`rules.gate_unless_confident`). The threshold never
  changes. It is reversible (`revert`, session rollback).
- **Model.** L2 logistic regression, or gradient boosting from 40 examples if
  it cross-validates 0.03 better (`classifier/learner.py`).
- **Features.** All come from the marker's own channel:
  - value, log, rank and area;
  - the mean and max of the 6 nearest neighbours, and the cell relative to
    them;
  - pixel features: mean, std, peak, membrane ratio, nuclear ratio, local
    background, contrast and gradient.
- **Labels.** About 40 + 40 automatic picks away from the gate, at weight
  0.5, plus labels a person gives. Clicks and imported labels weigh 1.0. MCP
  `classifier_annotate` labels are stored as `agent`, at weight 0.5, and
  never count toward calibration. Scores are calibrated only from 50 labels
  a person has given.

**Gaps for "learn the person's call in the band":**
1. **It can only remove positives.** `C_ADD` is None by default and is not
   exposed over MCP, so a cell the person calls real below the gate can
   never become positive. On lsp11385 CD8a, the person's real cells lie
   below the engine's gate.
2. **Labels need the import route.** The person's labels must go through the
   annotations import (`/classifier/annotations/apply`, origin `import`) to
   count fully.
3. **No held-out accuracy.** Labelled cells are forced to their labels, and
   the only cross-validation runs on the training examples.
   `tools/bench_classifier_wand/bench_review.py` simulates a labelled half
   against a held-out half. It reached 76–79 % against the gate's 70.8 %,
   with a recipe tuned on the same three images.
4. **No other channels.** Spill from a neighbour is seen only through the
   own-channel neighbour features.

**Next, if wanted:** an offline leave-one-out on the person's 23 CD8a cells,
using the classifier's own features and learner, with no reads and no
credits. If no feature separates their calls, the band is a coin flip, and a
compromise gate is the most anyone can do.

### 10.17 Run to run: three fresh v6 runs on LSP35766A (2026-12-02)

The person asked for three runs of `plexora ai run gating ... --engine v6
--on-limit extend`, each starting as if it were the first. Between runs, and
before run 1:
- `reset_gates(clear_provenance=True, include_approved=True)`.
- The gating answer memo, `.agent\memo\gating\<project>.jsonl`, was deleted.
  It is keyed on the packet and its image bytes, not the session, so after a
  reset it would replay the earlier run's answers.
- The panel context, `.agent\gating\panels\971ac4c97de877ac\panel_context.json`,
  was deleted. It holds the AI naming and the partner-review draws.
- The tool-result cache was deleted.

Kept: QC's results, QC's stain verdicts and the confirmed matrix (`mean_raw`,
log1p on). Every run started from gate revision `8610bbe0896acda9` and
replayed 0 answers. In every run the stored gates equal the session's finals.
Files, scripts and `comparison.csv` are in
`C:\Users\aj\Documents\plexora-gating-repro\LSP35766A-v6-2026-12-02\`.

| | run 1 | run 2 | run 3 |
|---|---|---|---|
| packets / credits / minutes | 169 / 1,115 / 15.6 | 186 / 1,198 / 15.8 | 177 / 1,170 / 15.5 |
| accepted / review / not binary / failed | 10 / 25 / 0 / 2 | 6 / 27 / 2 / 2 | 9 / 24 / 2 / 2 |
| screen flags | CD3E, CD19, panCK, CD11c | + CD11b | + CD11b, CD8a |

- **Gates.** 37 markers were gated in all three runs. 14 have the same gate in
  all three (2 of these are the failed KLF2 and NKG2A at their maximum). 24
  are within 0.25 log units, and 34 within 0.5. VIM (1.15), TUBB3 (0.79) and
  aSMA (0.58) are wider.
- **Cells.** Cells between the lowest and highest gate, as a share of that
  marker's QC-kept cells: Rb 96 %, TUBB3 56 %, betaTUBULIN 32 %, VIM 29 %,
  NGFR 18 %, CD69 17 %, CD11b 16 %, CD206 13 %, aSMA 11 %, HLADRA 11 %,
  CD8a 10 %. The rest are under 10 %.
- **States.** 27 of 38 have the same state in all three runs. Only 4 are
  accepted in all three: CD103, CD11c, HLAA and bCAT.
- **Disagreements are a choice between candidates, not drift.** VIM goes
  5.40 / 6.55 / 5.40, aSMA 3.85 / 4.43 / 3.85 and CD4 7.08 / 6.73 / 7.08.
  The readers' answers send the decision to a different candidate on the
  lattice.
- **The screen is steadier than the gates.** Its four core flags recur in
  every run.

This measures repeatability only. No ground truth was used.

### 10.18 v6 is the default (2026-12-03)

On the person's word, v6 (10.15: v5, then the screen's flags) is the default
engine for a project and for a dataset (`schemas.DEFAULT_ENGINE`). It changes
no gate, state or confidence, so v6's gates are v5's; v5 stays selectable.
The open items above (verdicts on a third image, not from LSP) still decide
whether the screen's flags are worth a person's first look.
