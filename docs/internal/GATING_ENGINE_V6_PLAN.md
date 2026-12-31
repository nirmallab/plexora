# Auto gating v6: a panel screen (plan)

Status: proposed 2026-12-01. Nothing is built. Each phase below ends in a
pre-registered test; a phase that fails has its code deleted and its result
added to the "Tried and not adopted" table in GATING_ENGINE_V2.md, section 5.

## 1. Why

On LSP35766A (session `gs_20261201T224725_ba391c`, colorectal cancer, 36
markers) v5 wrote gates the person then judged as follows:

| Marker | v5 | Person's verdict |
|---|---|---|
| Ecadherin | 4.97, 67 % positive, review | too low |
| panCK | 4.61, 46 %, review | stain failed |
| CD19 | 5.60, 2 %, review | stain failed |
| CD11c | 5.21, 23 %, accepted | too low |
| CD4 | 7.24, 7 %, review | right |

Twenty-six of 36 markers closed `manual_review_recommended`, so the flag
singled nothing out.

A review after the run, by the same model (claude-opus-5-5) through MCP tools,
found the four bad gates with about 13 images. What it did that v5 does not:

1. **It started from the whole panel after every gate existed, with no model
   involved.**
   - `gating_qc`: each marker's positive fractions, and how many cells each
     pair of gates shares.
   - Each gate against its channel's calibration background and noise ceiling.
   - These picked about 13 suspects of 36 before any picture.
2. **It asked comparative questions.**
   - Cells that two exclusive markers' gates both call positive (`quadrants`
     collage): whose stain is it?
   - Rows of cells below, at and above the gate.
3. **It looked at what the positives were and where they lay**, not only at
   cells near the gate. CD19's positives were blobs and a strip along the
   image's bottom edge.

It also got CD4 wrong ("too high"): looking with a numeric suspicion biased the
eye. Every look in this plan therefore asks a neutral question.

Run on this image's statistical starting gates, before any look, the
numbers already flag panCK, CD11c and the CD19–CD20 pair:
- **panCK:** 39–53 % of CD3E+, CD8a+, CD20+ and CD31+ cells sit above its
  gate.
- **CD11c:** 52 % of CD3E+ cells sit above its gate.
- **CD19–CD20:** a pair expected to share cells shares them only at chance
  level.

Ecadherin is flagged only weakly there: its gate is below the noise ceiling,
and 13 % of CD31+ cells sit above it. Its flag becomes strong after the reads
lowered its gate. CD4's starting gate (6.73) is flagged, rightly: the reads
raised it to 7.24.

This is one image with five verdicts. It motivates the plan; it is not
evidence.

## 2. What already exists

| Idea | In v5? | Detail |
|---|---|---|
| 1. A screen of every marker's gate against the others, at the end of the run | **No** | `gating_qc` (capabilities_autogate.py:562) computes pair contradictions, but read-only, and the engine never calls it. It reads the base panel (`context.for_project`), not the session's overlay with tissue edges and partner-review additions. `replan.rescreen` rechecks a review-closed marker against one partner when that partner is accepted. `reference_failed` only appends `stood_on_failed`, which no code reads (engine.py:2254). |
| 2. Comparative looks | **Partly, not in v5** | v1's T2 rows (below / at / above the gate), T4 flips and T3 bivariate rows are selectable but not the default. "Both sides of the gate" for `about_right` did not help (verdicts.py:31). Split looks were removed on 2026-10-20 (two markers got more than 0.30 worse). The `quadrants` layout is never used as a packet. Nothing samples all called positives. |
| 3. Routing and a ranked review list | **Partly** | `replan.after_close` routes each close. `gating_qc`'s `needs_review` is alphabetical, and nothing ranks the review list. |
| 4. Reference cells inside the cell panel | **Partly** | `positive_sentinels` is 0, "off until the reader audit" (hypotheses/__init__.py:180). Carrier anchors exist only for state markers. No panel draws negatives from an exclusive partner's positive cells. |
| 5. A screen once every marker has its base gate | **No** | Looks start while the bulk pass is still profiling. The scored start is computed just before each marker's first look (bulk.py:12, engine.py:2640). |

## 3. What can be reused

All of this is in biocognia-markers, which Plexora already installs. The
gating engine calls none of it today.

- **`uncertainty.reference_evidence` / `zones` / `reference_sets`**
  (uncertainty.py:271, 350, 551).
  - Places a marker's boundary from reference populations defined by OTHER
    markers only:
    - positive references: cells of markers expected to carry it;
    - negative references: cells of lineages that should lack it.
  - Uses robust medians and a spatial-block bootstrap interval.
  - `references_not_separated`: the carriers do not sit above the non-carriers.
    Either the stain failed or the relation does not hold here.
  - `references_not_around_gate` guards against a bad reference. lsp11385's
    CD4 negatives were CD4 T cells.
- **`scoring.gate_check` and `gate_local`** (scoring.py:316, 345).
  - Flags a subset marker whose positives mostly fall outside the marker it
    should sit inside.
  - Rescues it when its signal stands above its local background, taken from
    nearby cells of a sibling lineage.
- **`inference.spill_suspect`** (inference.py:1813): a positive explained by a
  brighter touching neighbour.
- **SCIMAP Pro autoPhenotype** (`scimappro/tl/_autopheno`).
  - `failedParents` (owner decision D20).
  - `outsideLineage` controls (WP37g): a marker must read higher in its own
    lineage's cells than in other lineages' cells.
- **The graph.**
  - 974 edges with a confidence each (strong 175, moderate 707, weak 92).
  - Tissue contexts and `also_on` exceptions.
  - No usable expected fractions: 9 markers, all housekeeping. So the screen
    leans on pairs and reference populations, not on expected percentages.

## 4. Lessons that bind this plan

From CANDIDATES_PLAN.md, PIXEL_EVIDENCE.md, GATING_REPLAN_PLAN.md and
GATING_ENGINE_V2.md:

- **The reader is the limit near the gate.**
  - The reader audit (E0.5): Opus balanced accuracy 0.49–0.54 on lsp,
    0.61–0.69 on CRC.
  - A second reader of the same picture adds nothing, and rewording does not
    help either.
  - So v6 changes what the reader is shown and where looks go, not how often
    the same cells are read.
- **No deterministic number may set or move a gate.** All of these were
  rejected:
  - the "gate below the spill-controlled exclusive background" check: right in
    direction 32 of 42 times, but over only 4 markers, and 0 of 2 on CRC;
  - background-ceiling and Otsu priors;
  - neighbour contrast.

  The screen only chooses which markers get looks, what is asked, and which
  candidates the reads choose among.
- **The new reason this is not the rejected check again.**
  1. It uses the bulk of reference populations (medians, with intervals),
     not a tail p99.
  2. It has a failed-stain outcome.
  3. It is scored as a review list against the person's verdicts. The
     baseline is the review flag's precision of 0.56–0.57 (PIXEL_EVIDENCE.md),
     and 26 of 36 markers on LSP35766A.
- **Pictures of suspects have hurt before.**
  - The replan packet's picture of the brightest positives read as "saturated
    haze" and kept a PD1 the numbers had called absent 6 times of 6.
  - Each look type in Phase 2 is tested on its own and dropped on its own.
- **Sonnet is not a drop-in reader** (+0.37 leniency on lsp). A cheap model
  gets text-only work.
- **The design rules** in GATING_ENGINE_V2.md section 1 hold:
  - the gate written is always one of the candidates;
  - the reader labels single cells blind;
  - code owns selection, stopping, confidence and writes;
  - biology is a prior, never a rule;
  - no marker-specific numbers;
  - never tune on LSP alone;
  - reject any change that makes a marker more than 0.30 worse.

## 5. Design

### 5.1 The screen (code only)

It runs per marker on a given set of gates, using the session's overlaid panel
(`Engine.panel_for`, not `context.for_project`).

| Signal | Source | Says |
|---|---|---|
| S1 reference boundary | `uncertainty.reference_evidence` | The boundary's interval vs the gate gives "too low" or "too high". `references_not_separated` gives "stain failed?". |
| S2 exclusive pairs | `bivariate` quadrants | Overlap against chance, and the share of the partner's **clear** positives above the gate. Clear positives sit above the partner's background ceiling, not merely above its gate, so an uncertain partner gate cannot propagate. Discounted where `adjacent_orphan_share` or `spill_suspect` says the shared cells are spill or segmentation (CD4–CD8a here: 0.82). |
| S3 subset pairs | `scoring.gate_check` + `gate_local` | The gate sits in the background, unless local signal rescues it. |
| S4 lineage control | `outsideLineage`-style | Own-lineage cells read no higher than other lineages' cells: stain failed. |
| S5 background | calibration anchors, `scoring.background` | Gate below the noise ceiling. Corroborating only. |
| S6 where the positives are | `regression.edge_ratio`, `spatial_tiles` | Positives sit along an edge or in a few blobs. |

Attribution:
- A pair signal names two markers. It is attributed to the one whose own
  signals agree.
- Otherwise it stays a pair suspect, settled by a look (L1).

Output: suspects ranked by agreeing signals and edge confidence, each with a
direction (too low / too high / failed / pair) and its evidence lines.

### 5.2 The cheap model's part (text only)

A `panel_review` packet, modelled on the replan packet (which worked
text-only):
- **Input:** the screen's table, the graph's caveats and `also_on` exceptions
  for the tissue, and the session's biology.
- **Output, per suspect:** keep, look again with reference cells, failed-stain
  check, or widen the window up or down.
- **Code checks every answer.**
  - Two draws must agree.
  - An action must match the screen's direction.
- **Task and model:** task `gating.panel_review`, capability `text_routine`
  (Haiku by default).
- **Example of what only text can add:** "CD4 is also on macrophages in this
  tissue, so CD4+ CD3E− cells are not a contradiction."
- **It is kept only if** it beats code-only rules in Phase 1.

### 5.3 Early: once every marker has its base gate

1. Add a barrier after the bulk pass. Compute every scored start first, then
   run the screen on those gates.
2. Use it to plan the looks:
   - Failed-stain suspects get the whole-image check (`qc_confirm`) before any
     cell-panel look is spent on them.
   - Order: markers whose clear positives make clean reference populations go
     first (well separated, strong edges).
   - S1's boundary interval joins the lattice as a candidate family `ref`, so
     the window can reach it. Ecadherin's window stopped at 5.87. This adds a
     hypothesis; it is not a prior.
   - The suspect's panels carry reference cells (L2).
3. Run the screen again after the last close (the late screen). It catches
   what the reads did: Ecadherin's flag was weak at its base gate and strong
   after the reads.

### 5.4 Looks

Only those that pass Phase 2 are kept.

- **L1 whose stain.** Cells two exclusive gates both call positive, each
  shown with both channels. One answer per cell: A, B, both, or artifact.
  This settles which gate over-calls.
- **L2 reference cells in the cell panel.**
  - Clear positives of an expected-carrier lineage, plus negatives from an
    exclusive lineage drawn at the band's own intensity (T cells in a panCK
    panel), shuffled in blind.
  - A reader who calls them stained is over-calling. The look is invalid, as
    sentinels already work.
  - This is the presentation lever E0.5 left untested.
- **L3 what the positives are.**
  - A random sample of all called positives, with their positions.
  - Question: real cells, or debris / edge / blobs?
  - Highest risk, given the replan-picture result.

### 5.5 Routing

**As built (2026-12-02):** flags only. The person chose this after the look
that reopened suspects failed (GATING_V6_ATTRIBUTION_PLAN.md 10.3 and 10.15).
The suspects head the ranked review list with their evidence, and nothing is
reopened. The planned routing below is not built.

- **Reopen a marker the late screen flags**, with the window widened in the
  flagged direction and L2 cells in its panels.
- **Read `stood_on_failed`:** reopen dependents whose reference failed.
  panCK leaned on Ecadherin's unchecked gate.
- **Failed-stain suspects** go to the existing whole-image check.
- **The review list is ranked by the late screen**, and `manual_review` is kept
  for markers the screen still flags after their looks.

## 6. Phases

### Phase 0: ground truth (needs the person)

Needed: per-marker verdicts (right / too low / too high / failed) on at least
3 finished sessions, from at least 2 tissues or platforms, with at least 40
markers judged.

| What | Where | Status |
|---|---|---|
| This run's verdicts | memory `lsp35766a-autogate-misses` | 5 markers |
| `truth_lsp11385_user` | `docs/internal/bench/runs/perf-2026-10-29/live` | gates |
| CD163 and CD31 cell calls on LSP23402 | memory | — |
| Labelled cell sets (`runs/2026-10-09-labels*`), `truth_dev.json`, held-out PCA images (`~/gatevision/heldout`) | — | **Not on this machine** |

A small page that shows each marker's t2 rows and records a verdict would make
this about 5 minutes per image.

### Phase 1: the screen offline

No engine change and no reader cost.

- **Build `tools/bench_gates/panel_screen.py`.**
  - It reads a finished session.
  - It runs S1–S6 at three sets of gates: base, GMM and final.
  - It writes the ranked list.
- **The cheap-model test:** replay `panel_review` from the screen's table with
  Haiku, Sonnet and Opus. Cost: cents.

Pre-registered bars, on every image with verdicts:

- **Late screen.**
  - A list of at most a third of the panel holds at least 70 % of the markers
    judged wrong or failed.
  - Precision at least 0.70.
  - No image below 0.50 precision.
- **Direction:** right for at least 75 % of the flagged wrong markers.
- **Early screen:** recall at least 0.50 of the markers that ended wrong.
  Otherwise v6 keeps only the late screen.
- **Cheap model:** its actions agree with the verdicts at least 10 points more
  often than the code rules alone. Otherwise code rules only.
- **Fail:** delete the tool and record the numbers.

### Phase 2: the looks offline

Suspects only, using `reader_audit.py`-style renders and the gateway dev
route. Each of L1, L2 and L3 is tested alone.

- **L1 and L3:** direction right in at least 75 % of cases, and never
  reversing a marker the person called right in more than 1 of N.
- **L2:**
  - Balanced accuracy on the E0.5 cells (if they are found) up by at least
    0.10 on both cohorts.
  - Readers calling exclusive-lineage reference cells stained must predict the
    markers judged too low.
- **Fail:** that look's code is deleted.

### Phase 3: build v6 (opt-in)

- `schemas.ENGINES` gains `"v6"`. v5 stays the default.
- Only the parts that passed are built: 5.1, 5.3, 5.5, the passing looks, and
  5.2 if kept.
- Bump `hypotheses.VERSION` (rule 7: the same answers would now choose a
  different gate).
- Add synthetic tests, then run the full suite.
- Land as **one merge**, so `git revert -m 1 <merge>` removes it, as was done
  for the token changes (7c34fd51).

### Phase 4: live A/B, v5 against v6

- Use `tools/bench_gates/run_arms.py` on scratch data roots, in propose mode.
- At least 3 images (at least 1 not LSP), 2 runs per arm.

Bars:
- markers judged wrong reduced by at least 30 %;
- no marker more than 0.30 worse;
- review-list precision at least 0.70, and the list at most half the length
  of v5's;
- run-to-run spread not larger;
- credits per marker at most +25 %.

Fail: revert the merge and record the result.

### Phase 5: release

- Make v6 the default, or opt-in for one release (the person decides).
- Docs:
  - regenerate `plexora_intelligence/guest.json` (gone since 2026-12-30: Plexora no longer registers in the BioCognia Intelligence app);
  - update the skills (gate-image, gate-review), SKILL.md and
    AUTOMATIC_GATING.md;
  - write a new GATING_ENGINE_V6.md.
- **Quotes:** re-measure credits and calls per marker from `trace.sqlite`, and
  update the platform's `catalog.ts` FEATURES before release. A run must fit
  inside the estimate shown (memory `ai-run-quotes`).
- Then the desktop release.

v5 shipped on synthetic tests alone. v6 would be the first engine accepted on
a live A/B.

## 7. Naming

"v6" already names hypotheses VERSION 6 in the bench tools: `bench_v6.py`,
`replay_v6.py`, `ablate.py ABL=v5`, and CANDIDATES_PLAN.md. The engine will be
`engine: "v6"` in session options, and those tools' docs will say
"hypotheses v6" to keep the two apart.

## 8. Open questions for the person

1. Where are the labelled cell sets, `truth_dev.json` and the held-out PCA
   images? Or will you give verdicts on 3 or more finished sessions instead?
2. Which images: this one, LSP23402 and LSP23362, and a non-LSP set?
3. On release: v6 as the default, or opt-in first?

## 9. Results so far (2026-12-01/02, uncommitted)

Ground truth on this machine: the person's verdicts on LSP35766A's v5 run
(Ecadherin too low, panCK failed, CD19 failed, CD11c too low, CD4 right) and
their 33 hand gates on lsp11385. Nothing else (section 8, question 1).

**Phase 0.** Only the two sets above.

**Phase 1, late screen (`tools/bench_gates/panel_screen.py`).**

| screen | lsp11385: person's gates flagged | lsp11385: one gate moved 0.5, caught | LSP35766A at v5's final gates |
|---|---|---|---|
| VERSION 1 (as planned) | 10 / 33 | 24 / 66 | not run: failed the bar |
| VERSION 2 | 1 / 33 (TCF1) | 5 / 66 (4 of 33 down, 1 of 33 up) | CD19, CD11c, panCK flagged; Ecad missed; CD4 not flagged |
| VERSION 3 | 1 / 33 | 5 / 66 | as VERSION 2 |

VERSION 2 and 3 were revised on the same two images they are scored on: their
numbers are fitted, not held out. VERSION 3 only adds `everywhere`, set on the
synthetic scene (a gate deep in its background was never suspected). Applied
to every marker, that fallback flagged 5 of the 33 lsp11385 gates, so it was
limited to markers positive in at least half the cells.

**Phase 1, early screen** (base gates): 1 of 4 wrong markers. Dropped.

**Phase 1b, cheap model.** Haiku reading the screen's table, two draws
agreeing, did worse than the code rules (image A: recall 1 of 4; image B: 4
false alarms). Dropped: code rules only.

**Phase 2, looks** (blind Opus subagents, LSP35766A):
- **L1, whose stain** (quadrants): right on 3 of 3 wrong markers, and blamed
  CD4.
- **L3, overview + random positives:** right on 3 of 3, and called CD4 too
  low.
- **L2, reference cells in panels:** too noisy. Dropped.

L1 and L3 are built as one `screen_check` packet, shown only for screen
suspects, so CD4 is never shown.

**Phase 3, built opt-in** (`schemas.ENGINES` "v6", `DEFAULT_ENGINE` still
"v5"):
- `autogate/screen.py`;
- `screen_check` (packet, answer, transition), read by two blind readers
  through `second_verdict`;
- `review_order` in the status;
- `--engine` on `plexora ai run gating`;
- `tests/test_gating_screen.py`.

**Phase 4, one live run only. Not the A/B the bars ask for.**
- **Setup:** session gs_20261202T030140_2d080c on LSP35766A in apply mode,
  through MCP, with no credits; the wallet could not cover the run's quote.
  - `agent` was v5's harness name and `reuse_answers` was on, so 65 packets
    identical to v5's were answered with v5's answers.
  - The rest were read by Opus subagents, the model v5's run used for every
    gating task. First readings, second readings and third readings went to
    separate workers.
  - The MCP process held screen VERSION 2. It gives the same suspects here.
- **What the screen did:** it reopened CD3E (exclusive evidence from CD20,
  CDX2, panCK and CD11c: CD3E positive in 98 % of CDX2's clear positives) and
  CD11b (AUC 0.58; only 27 % of CD66b's clear positives positive). Two blind
  readers called each gate too low. Both are now closed for review at their
  gates. **The person (2026-12-02): CD3E is mostly right; CD11b is slightly
  high (about 5.25).** So both reopenings were wrong, and both looks said
  "too low": one false alarm, and one gate that was too high.
- **The person's five markers, v5 → v6:**

  | marker | verdict | v5 | v6 | changed by |
  |---|---|---|---|---|
  | CD19 | failed | review 5.6 | technically_failed | base reads; the screen does not read failed markers |
  | CD11c | too low | accepted 5.21 | review 5.98 | base reads |
  | Ecadherin | too low | review 4.97 | accepted 5.30 | base reads |
  | panCK | failed | review 4.61 | review 4.61 | unchanged |
  | CD4 | right | review 7.24 | review 7.24 | unchanged |

  The v5 → v6 differences on these five came from reads that were not
  replayed, not from the screen.
- **The screen missed panCK** at the same gate it flagged at v5's gates. With
  CD11c's gate up from 5.21 to 5.98, panCK's evidence came from one partner,
  not two. A suspect depends on the other markers' gates.
- **Cost:** no credits. About 0.9 M subagent tokens over 16 worker launches,
  and one hit on the 5-hour usage limit.
- **Bars** (3 or more images, 2 runs per arm, propose mode): not evaluable
  from one run. **Not a pass and not a fail.** v6 stays opt-in and
  uncommitted.

**Needed next:**
- verdicts on 2 or more further images, at least one not from LSP;
- then the Phase 4 A/B as written.

Next plan: GATING_V6_ATTRIBUTION_PLAN.md (which gate a conflict belongs to,
with few or no partners, and an Opus reviewer), written before any test.
**Its result (2026-12-02, section 10 there):**
- The attribution rule failed and is deleted.
- The `screen_check` look said "too low" of every gate shown to it that was
  not too low, so v6 as built reopens right gates.
- Whether v6 keeps the look, replaces it, or is dropped is open, for the
  person.

**Released (2026-12-03, the person's decision):** v6 is the screen as flags
only (GATING_V6_ATTRIBUTION_PLAN.md 10.15) and the default engine for a
project and for a dataset (`schemas.DEFAULT_ENGINE`). It decides every gate
as v5 does; v5 stays selectable (`--engine v5`).
