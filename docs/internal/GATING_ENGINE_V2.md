# Gating engine v2: how it works, how it was measured, where it fails

> **Renamed 2026-11-05:** the engine this document describes is registered as
> `v3` (`v2` and `candidates` are accepted as its earlier names). Engine `v4`
> runs it for a dataset's groups of aligned images; see
> [GATING_ENGINE_V4.md](GATING_ENGINE_V4.md).

Handoff, 2026-10-22. For engineers who will work on automatic gating next.

## Status

- **Branch:** `feature/gating-candidates`. Not merged.
- **Names:** v2 was first called the "candidates" engine. v1 is the rows
  engine, first called "classic".
- **Default:** v2 is the default engine, `schemas.DEFAULT_ENGINE`. v1 stays as
  the alternative.
- **The first names still work:** `classic` and `candidates` are accepted
  everywhere an engine is named (`schemas.ENGINE_ALIASES`).
- **Old sessions:** a session stored before the engine option existed
  resumes as v1.
- **Rule revision:** v2's decision rules carry their own revision,
  `hypotheses.VERSION` (6 at the time of writing). The engine name and the
  rule revision are separate.

**Where the detail lives:**

| what | where |
|---|---|
| every measurement and design decision, in order | `docs/internal/bench/CANDIDATES_PLAN.md` |
| the gating system as a whole | `docs/internal/AUTOMATIC_GATING.md`, §2f for v2 |
| this engine's code | `plexora/plugins/gating/server/autogate/hypotheses/` |
| the earlier review handoff (state before VERSION 6) | `docs/internal/bench/HANDOFF.md` |

## 1. What v2 is, and why it exists

A marker that needs a look is decided by choosing among candidate gates, not
by moving a gate.

- **The candidates:** the marker's lattice of candidate thresholds
  (`autogate/lattice.py`) is fixed before any look. The candidates compete as
  hypotheses.
- **The reader's job:** it is shown *blind* panels of single cells: numbered,
  shuffled, with no value, call or gate anywhere. It labels each cell
  `own_stain`, `not_own_stain`, `uncertain` or `artifact`.
- **Code's job:** it turns the labels into a probability for each candidate.
  It picks the gate, decides whether to look again, and closes the marker,
  either accepted or sent to review with a stated reason.
- **The reader never picks a gate or a direction.**

**Why.** The motivating measurement was on 12 held-out PCA images:
- **The lattice was already good enough.** It held a point within 0.2 of the
  person's gate for 93 % of markers. Choosing the best point every time (the
  *oracle*) gives MAE 0.08.
- **v1 ended far from it.** v1's looks ended at MAE 0.368.
- **So the error is in choosing, not in generating candidates.** v1 asks the
  hardest question for the job: which way should a moving gate go? It also
  shows each cell's value and current call in the caption, so the reader is
  not blind.

**The person's design rules.** These bind every change.

- Candidate gates are competing hypotheses. They are never averaged, and the
  gate written is always one of them. Each marker in each image gets one
  scalar gate.
- The reader labels single cells blind. A cell is never shown twice for one
  marker.
- Code owns selection, stopping, confidence and writes.
- The marker's own stain is the criterion. Partner markers are context, never
  proof.
- The classifier is a discrepancy detector. It never moves a gate by default.
- Biology is a prior, never a rule.
- No marker-specific numbers in code. Every `[cal]` constant changes by hand,
  with a VERSION bump and a bench on frozen data.
- Never tune on the LSP images alone: their signal is better than most images'.
- A change that makes any marker more than 0.30 worse is rejected, even when
  the mean improves.
- A marker is never accepted because it ran out of looks. Every gated marker
  ends with a value.

## 2. Architecture

```
session start (shared with v1)
  profile every marker, fit, scored start (scoring.py), lattice (lattice.py)
  T1: clean splits settled on an audit sheet, no look needed
  display check, absence check, panel context, replan    (shared with v1)
        |
        v  a marker that needs a look: t2_confirm becomes cell_panel (engine._to_panel)
hypotheses/candidates.py   the candidates (lattice points, nearer than 0.1 merged),
                           the surveyed window, the prior = the scored start
hypotheses/panel.py        sample the cells: 20 from the intervals between
                           candidates + 4 clear negative sentinels, spatially
                           spread, shuffled, numbered; runs as the table op
                           gating.autogate.panel_cells, so it works on a data node
packets.py                 the cell_panel packet (collage: morphology / context /
                           expected partner / not-expected partner), no numbers
        |  reader labels each cell
        v
hypotheses/evidence.py     counts per interval and stratum (crowded / isolated);
                           Beta(own + 1/2, not + 1/2) per interval, 400 seeded draws,
                           isotonic (PAV) per draw, the candidate with the fewest
                           cells wrong per draw -> P(c* = j) for every candidate
hypotheses/controller.py   decide: plateau = {P >= 0.1} + argmax; leader = the
                           plateau member nearest the prior; resolved when
                           P(best gate within 0.2 of the leader) >= 0.8 and no
                           side is thin; else plan the next look by value of
                           information (voi_plan) or close with a reason
hypotheses/__init__.py     the unit state machine: looks, validity (sentinels),
                           growth (step past the lattice edge, split a wide
                           mixed interval), close, confidence
        |
        v
written (or proposed) gate, plus the review note (the plateau with each member's P)
whole-image check, classifier layer beside the gate     (shared with v1)
```

| module | lines | what it owns |
|---|---|---|
| `hypotheses/__init__.py` | 770 | `PARAMS`, `VERSION`, `V5_RULES`; the per-unit state machine (start, next look, answer, close); sentinel validity; growth; confidence |
| `hypotheses/controller.py` | 630 | `support` (the decision); `thin_sides`, `eligible`, `crowding`; `voi_plan` (where the next look's cells go); `REASONS` |
| `hypotheses/evidence.py` | 590 | counts and strata, `posterior` (Beta draws + PAV), `plateau_leader`, `equivalence` (candidates that differ by fewer than `material` cells), `look_gains` |
| `hypotheses/panel.py` | 150 | `panel_cells` (the table op), `crowded`, `arrange` |
| `hypotheses/candidates.py` | 110 | the candidate set and its window |
| `hypotheses/calibration.py` | 165 | confidence levels; a logistic table, not fitted yet |
| `hypotheses/classifier_check.py` | 200 | `classifier: check`: one look at cells the classifier disputes. Off by default; no trust table exists |
| `explain.py` | 490 | `build`: the gate's `review` record in its provenance (below). Pure; shared with v1 |

### What a gate's provenance says about its partners

Every write puts a `review` record in the gate's provenance detail
(`Engine._write`, and the slimmer row `Engine.close` writes when nothing is
written). The viewer reads it: the channels it names come on beside the marker
when the user picks it in Thresholding, and its notes show over the image
(`gatingReviewChannels.js`, `gatingReviewNotes.js`).

- **What was drawn is recorded per look.** `Engine.note_partners_drawn` keeps
  `unit["partners_drawn"]`: one entry a look (`{look, kind, tiles, plot}`,
  `look` the packet's ordinal in `unit["packets"]`), filled by `hypotheses.packet`
  and `_pooled_packet` (`cell_panel`), `packets._multiview` (the three v1 look
  kinds, tiles on), the v1 T3 collage's reference panel (tiles off), and the
  context sheet's density plot. A rerender replaces its look's entry.
- **`explain.build` names only what the unit recorded as drawn or leaned on.**
  The condition a gate was fitted within, the chosen carriers, the drawn tiles
  and plots, the references the purity check ran against, the lineages it was
  checked on, and a scored start's partners (named, not switched on). Never
  the vocabulary's partners wholesale, nor `evidence_plan`'s plan on its own.
  Partners left out (`carriers.skipped`, `evidence_plan.avoided`, not gated
  yet) go to `not_used`.
- **Bounded.** At most 6 partners, notes of 600 characters, 4 uncertainties;
  numbers as plain floats (`provenance._write` keeps a numpy scalar as a
  string).
- **Older rows have `review: null`.** The viewer then shows the row's `reason`
  and switches nothing on. A gate an agent set by hand (`agent_set`) clears
  any earlier session's record.

The packet loop is the same for both engines. `gating_next` and
`gating_answer` run it, and the `gate-packets` skill drives the workers.
`packets.ENGINE_ONLY` decides which guide texts and answer kinds a session is
sent:
- **v2's only kind** is `cell_panel`.
- **v1's kinds** are `t2_confirm`, `t3_biological` and `t4_candidates`.
- **Conditional gates and markers without candidates** fall back to v1's looks
  inside a v2 session (`hypotheses.active`).

### The decision, in more detail

- **Evidence.** For each interval between adjacent candidates, the share of
  `own_stain` among definite reads is drawn from Beta(own + 1/2, not + 1/2).
  - An interval never read stays at one half, with weight zero.
  - Each draw is made monotone with isotonic regression (PAV), weighted by the
    cells each interval holds.
  - The candidate that would call the fewest cells wrong wins the draw.
- **Candidate probabilities.** Over 400 draws this gives P(c* = j) for each
  candidate. The draws use common random numbers, seeded by the unit, so a
  replay is exact.
- **The leader.** The plateau is every candidate with P >= 0.1, plus the most
  probable one. The leader is the plateau member nearest the scored start.
  - This tie-break toward the prior keeps the spread down.
  - The alternative tried was a resolving member leading
    (`PARAMS["leader"] = "resolving"`). It was measured three times and was
    not better (section 5).
- **Resolved.** P(the best gate is within 0.2 of the leader, or changes fewer
  than `material` cells) >= 0.8, and no interval beside the leader has fewer
  than 5 definite reads while it still has unshown cells (`thin_sides`).
- **Sampling.** The first cells go to thin sides, and one cell to any interval
  never shown. The rest go by the expected rise in the best P(within) from 8
  more reads per interval, capped at 8 cells an interval.
  - **Early stop:** a whole look that could not raise P(within) by 0.02 closes
    the marker as `looks_uninformative`, never while a side is thin.
- **Strata.** A cell is *crowded* when the brightest of its six nearest
  neighbours is brighter by more than the tolerance. This uses table features
  only, no pixels.
  - With at least 5 definite reads of each kind, shares are weighted by the
    cells each kind holds.
  - A marker whose crowded cells hold most of the `uncertain` reads may
    resolve on its isolated cells. It is flagged `isolated_only`, and its
    confidence is capped.
- **Validity.** Four clear-negative sentinels go in every panel. A look where
  two of them read `own_stain` is invalid; two invalid looks close the marker
  as `readers_unreliable`. Sentinel miss rates are recorded as calibration
  features, never as evidence.
- **Growth.**
  - `step` adds a point past the lattice edge, but only once the leader beats
    its rivals.
  - `split` cuts a wide mixed interval whose reads are ordered by value
    (one-sided Mann-Whitney, p <= 0.05).
  - An added point may lead only after 5 reads on each side.
  - `split_at_close` is off.
- **Close reasons** (`controller.REASONS`):

  | reason | what it means |
  |---|---|
  | `budget_exhausted` | `panel_looks`, default 3, used up |
  | `looks_uninformative` | another look could not settle it |
  | `unreadable` | most reads `uncertain` after 2 valid looks |
  | `readers_unreliable` | the sentinels failed twice |
  | `no_identifiable_boundary` | `not_binary`: the stain rises with the value |
  | `positives_not_confirmed` | a rare tail not confirmed |
  | `unresolved_evidence` | the reads leave it undecided |
  | `flat_reads` | own stain read about as often at every value, in under half the cells |

  A review closure writes the leader and records the plateau, so the note can
  say "7.31 or 7.69, reads split 0.55 / 0.35". `readers_unreliable` and
  `flat_reads` write the start instead: their reads cannot choose a leader.
  `flat_reads` (`controller.flat`, `PARAMS["flat_reads"]`) needs 2 looks and
  16 definite reads, every read interval's pooled share under one half, the
  lowest at least 0.15 and all within 0.15. ImageLSP23362 PD-1 (2026-11-02)
  read 0.25 to 0.38 from 6.44 to 7.22 -- a haze across the field read
  `not_own_stain` -- and, with the fewest cells wrong always the highest
  candidate, stepped to 7.47 against a start of 6.88. Reads unstained low
  down (0 below the floor) are a gate above them and still step. The
  thresholds come from that one marker; replayed over the six stored v2
  sessions here, the rule fired on it alone.
- **Out of looks: the leader the reads resolve on** (VERSION 7,
  2026-11-03, `leader: "resolving"`). Of 96 markers in six stored runs
  (LSP23362 arms 3-5, LSP23406 V3 and base V2, LSP23402 with Claude
  readers), 31 closed `budget_exhausted`. 2 of them had reads settled on
  another candidate than the leader nearest the start, and closed for
  review at the gate the reads disfavoured: LSP23402 CD45, 6.92 led at P
  0.11 near it with 7.35 at 0.80; LSP23406 Ki-67, 6.75 at 0.16 with 6.23 at
  0.84. Now a plateau member the reads resolve on leads first. It costs no
  look, and it moved no leader on its first live run
  (`gs_20261103T202129_72bd5f`).
  - **Tried and taken out: one more look.** 17 of the 31 had settled
    reads, but a check before the leader may stand had no look left: a
    point past the range's edge (9), a split beside it (2) or a rare
    marker's tail (6). The other 12 had reads still split. One extra look
    was tried for each: the missing check, or a close look of 12 cells from
    between the leader and its rivals, drawn at twice the side. In two live
    runs of LSP23402 (`gs_20261103T202129_72bd5f`, and
    `gs_20261103T234637_8f5e23` with leans on), 12 extra looks were taken
    and one marker was accepted after one (CD45, in the run with leans). An
    answered check raised the next one at an edge: CD20's look past the edge
    settled 7.75 and left a split above it. The run took 49 looks against
    the V3 run's 40, and a close look is about 1.26 MP against a look's
    0.59. The gates moved 0.16 a marker from the V3 run, the same as between
    two runs of the same engine. Taken out.
- **Leans, and unreadable meaning clearly most: tried and taken out**
  (2026-11-03). Two runs of LSP23402 with one reader and one planner review
  differed by 0.15 a marker and closed 8 and 3 markers `unreadable`; of the
  cells both read, the disagreements were nearly all a word in one run and
  `uncertain` in the other, almost never opposite words. Two rules were
  tried against that: a lean on an `uncertain` cell (`own` / `not`)
  counting half a read, and `unreadable` holding the low end of the
  uncertain share's one-sided Wilson interval (z 1.645) against 0.5, not
  the share. A third run (`gs_20261103T234637_8f5e23`; same reader, review
  and seed):
  - Readers leaned on 68 % of their `uncertain` cells, and a lean matched an
    earlier run's word on the same cell 56 of 64 times (a word: 121 of
    125). But 69 % of all cells were read `uncertain` (57 % and 52 % in the
    runs before): offered a lean, the reader gave fewer words. Counting a
    lean as half, the cells an earlier run read firmly kept about as much
    (157 of 210, against 93 of 120 between the earlier runs).
  - Closed `unreadable`: 2 (before: 8 and 3); the same reads with leans off
    close 7, under either bar. Fewer `unreadable` is a change of label,
    not of outcome: those markers close for review out of looks instead.
  - The gates moved 0.16 a marker from the run before, as that run did from
    the first. 11 markers started at the same point in all three runs and
    still spread 0.14 to 0.37: the variation is in the reads, not the
    start.
  - Against the user's 8 corrected gates (CD20 left out), 0.24 a marker off
    (before: 0.31 and 0.35), inside the run-to-run spread. The three runs'
    mean is 0.29 off: the error is a bias per marker, not noise, and no
    rule that steadies the runs can remove it. In the band between the
    user's gate and the engine's, the reader's words go against the user's
    gate (CD163, user 6.75, engine 7.29: 4 own, 14 not; CD31, user 6.78,
    engine 6.51: 21 own, 4 not), or there are none (PD-L1: 37 of 44
    `uncertain` with no lean, so the start decides).
  - Shown those cells, the user called every CD163 one negative: weak
    signal, with strong positives elsewhere in the field. That includes
    the 4 the reader called own. They called most of the CD31 own-stain
    cells positive: cells beside a vessel carry its stain, because vessels
    do not segment. On both, the hand gate was off, not the engine. A
    user's hand gate is not their cell-level call. Score a change on the
    cells between the two gates, judged by the user, not on the distance
    to their gate.
  Both rules were taken out.
- **VERSION 8 (2026-11-23).** A marker that closes for review is written at
  the plateau's likeliest member, not the leader nearest the start
  (lsp35766_p193_2 CD31: reads 5.04 at P 0.82, written 4.85 at 0.15). A
  marker whose stain is off the compartment the graph names on this image
  (QC `CELLS_VERSION` 8, `qc/server/cells/compartment.py`; measured by
  gating itself when the QC result lacks it) has a `compartment_note` in
  its looks: judge the stain where it sits in the cell. Two live runs per
  arm against the owner's gates: TCF1 on LSP11385 (flagged; its non-specific
  binding) 0.91 -> 0.13 from the owner's gate, CDX2 on lsp35766_p193_2
  (flagged) 0.25 -> 0.17.
  - **Tried and taken out: density-aware panel sampling** (2026-11-23). The
    image's densest third of cells (30th-neighbour distance) found from
    positions before any look, each interval drawing at most a quarter of
    its cells from it (fibrous stains kept on the spread draw). Four live
    rounds against the current draw on lsp35766_p193_2, cell-shaped markers
    (CD3E, CD4, CD69, IBA1, bCAT, Ki67, HLADRA, E-cadherin): mean distance
    to the owner's gates 0.307 -> 0.311, 3 better, 3 worse, 2 the same. The
    reads' run-to-run spread (IBA1 6.80 and 7.86 under one setting) was as
    large as any effect. Reweighting stored reads by density tier (offline
    replay of three runs) did not help either. Do not re-propose it without
    a new reason.
- **Carriers** (2026-11-02, `PARAMS["carriers"]`). A `state` marker's
  carriers are the lineages whose cells carry it: its stated `subset` /
  `subset_any` partners of a lineage role, plus those both draws of the
  partner review name (`ReviewEntry.carriers`), the narrowest only
  (`context.carriers_for`; CD45 goes when CD3 is there). They join
  `Engine._links`, so the marker waits for their gates.
  - **Populations:** of the carriers gated in the run, those whose cleaned
    cells (as the split is fitted in them) are above the marker's Auto gate
    more often than all cells are (`bivariate.carrier_enrichment` > x1,
    `min_enrichment`: x1 is "no more often than any cell", the null, not a
    tuned bar), and of those the two holding the most of its positives
    (`Engine.carrier_populations`; with no Auto gate or start, the most
    cells). A named lineage can look enriched only through the carrier
    cells touching it.

    LSP23362 PD-1 (enrichment raw, then cleaned):
    - CD68: x1.9, then x0.30 once the T cells touching it were cleaned out.
    - T cells: x1.9 cleaned.
    - CD20: x3.2 cleaned, though only 1,066 of 5,946 cells were left.

    Run by cell count, the choice took Pan-CK for PD-L1 (x0.07) and CD45 for
    Ki-67 (x0.18). Unlike a reference, a gate
    closed for manual review serves (grade `review`): the whole population
    stands beside it in the start and the cleaning test catches a split its
    errors make; `technically_failed` and `no_positive_population` gates
    (written at the column's maximum) and pending ones do not
    (`Engine._carrier_grade`). The populations are
    frozen on the unit (`unit["carriers"]`), in its ledger fingerprint and
    `reference_failed`'s set.
  - **Start** (`Engine.carrier_start`, in `propose`): per carrier,
    `bivariate.carrier_fit` -- the marker's split inside the carrier's cells
    and inside them cleaned of the lineages the carrier excludes. Usable
    from 500 cleaned cells when the split holds within the tolerance (0.2)
    three ways: on cleaning (a contamination's split moves), in every
    gated lineage all the listed carriers exclude (`Engine._marker_controls`:
    the marker is not common there, so the same split there is the
    channel's background; the marker's own exclusions are derived through
    one carrier at low confidence, and arm 5's review stated none, so PD-1's
    background split passed on them), and over 30 bootstrap redraws of the
    cells (`wander`: the
    move that `resolve_p`, 0.8, of the redraws stay within -- the engine's
    own bar for a gate very likely within the tolerance; a split the fit
    places by chance moves, and so does one the Auto gate's pooling places
    two ways when a third component splits one group). Usable splits join the scored candidates
    (`carrier:<marker>`, in `lattice.SCORED`/`PRIORITY`,
    `candidates.ESTIMATORS`), and the start is the median of the scored
    start, the Auto gate and each usable split. LSP23362 (arm 4):
    - FOXP3: 5.86, 6.32, 6.60 inside CD4+ (wander 0.08) and 6.71 inside
      CD3e+ (0.17; 5.54 in the tumour cells) -> 6.46.
    - PD-1: no usable split. Inside CD3e+ (cleaned to 14,383 cells) it split
      at 6.45, at 6.46 in Pan-CK+ tumour cells, which do not carry PD-1, and
      redraws moved it up to 7.09.
    - Earlier, inside CD68+, the split moved 6.54 -> 6.24 on cleaning out the
      T cells: the contamination's.

    The separation d is recorded, never a bar. With this fit, one lopsided
    peak alone scores d of about 2: simulated from a skew-normal fitted to
    each carrier's cells, the 95th percentile ran 1.87-2.17. Meanwhile,
    FOXP3's real splits scored 2.5-2.8, and PD-1's background split scored
    0.96. A likelihood test of two groups against one skew-normal or
    skew-t peak did not separate them either: it called the FOXP3-in-tumour
    control two groups. Only comparisons with something in the image did.
  - **Panels:** 18 borderline cells (drawn as before, each marked `carrier`
    for the record), 4 negatives of which 2 are carrier cells, and 2
    anchors -- carrier cells above the range's top by the tolerance that
    stand above their neighbours' mean by it (`panel.stand_out`), only from
    a pool of 5 x anchors x (looks + 1). A table operation of its own
    (`gating.autogate.panel_cells_carriers`): an older node refuses it and
    the look is today's.
  - **Strict anchors:** both read `not_own_stain` discard the look, once the
    reader has read `own_stain` on some evidence cell (`sentinel_check`
    `own_read`) -- a marker with no positives ends
    `positives_not_confirmed`, never `readers_unreliable`. With
    `redraw_invalid` a discarded look does not count against `panel_looks`
    (`controller.looks_spent`); two still close the marker.
  - Why only through the start and the reads: the gate is one threshold
    for every cell, scored on the cells it gets wrong over the whole
    population (`evidence.losses`), so showing carrier cells and weighting
    their reads back would not move it in expectation. The replay tools
    turn every rule newer than the stored sessions off (`NEWER_OFF`).
- **Confidence.** P(within 0.2), mapped to levels by `calibration.LEVELS`.
  **It is not calibrated** (section 4, F1).

### The constants

Every `[cal]` constant is in `hypotheses.PARAMS`. Changing one needs a VERSION
bump and a frozen bench. These matter most:

| constant | value | what it sets |
|---|---|---|
| `panel_cells` | 20 | cells per panel |
| `sentinels` | 4 | clear negatives per panel |
| `tolerance` | 0.2 | the band "within" is judged against |
| `plateau` | 0.1 | P a candidate needs to join the plateau |
| `resolve_p` | 0.8 | P(within) needed to resolve |
| `draws` | 400 | posterior draws |
| `added_min_reads` | 5 | reads a side before an added point can lead |
| `voi_cap` | 8 | most cells to one interval |
| `voi_epsilon` | 0.02 | smallest rise worth a look |
| `strata_min_reads` | 5 | reads of each kind before strata are used |
| `panel_looks` | 3 | looks before review (a session option) |

## 3. How it was measured

The person's gates were the reference throughout. Gates are in the table's
units, log1p.

| test | what | v2 | v1 |
|---|---|---|---|
| lsp11385_2, 3 runs, Opus | MAE / spread / packets per marker | 0.226 / 0.285 / 2.73 | 0.291 / 0.126 / 2.59 |
| E2 dev campaign: LSP11321, LSP11361, LSP11761 (17 markers), p193 (6 gated); 3 runs each, Opus, propose | MAE / within 0.2 / 0.4 or more off | 0.277 / 55 % / 20.5 % | 0.273 / 58.5 % / 21.1 % |
| same | accepted share (MAE) / review MAE | 33 % (0.14) / 0.296 | 83 % (0.21) / 0.315 |
| same | spread / packets per marker / oracle MAE | 0.288 / 2.63 / 0.096 | 0.252 / 2.84 / 0.079 |
| same, against the person's rechecks of 17 markers (ranges where they gave one) | MAE / 0.4 or more off / accepted MAE | 0.203 / 11 % / 0.130 | 0.208 / 12 % / 0.165 |

- **Paired difference** over 57 markers, v1 minus v2: -0.005 on the original
  gates and +0.005 on the rechecked ones. Both 95 % CIs span zero.
- **Per image** (rechecked truth): v2 is ahead on LSP11361 and p193, v1 on
  LSP11321 and LSP11761.
- **The person's verdict** after reviewing the gates: "overall it is doing a
  good job".
- **The person's own gates moved.** Five of their 17 rechecks moved their own
  gate by more than 0.3; the mean move was 0.21. A single human gate is not a
  0.2-tight truth.
- **Records:** in the main checkout, gitignored, under
  `docs/internal/bench/runs/2026-10-22-e2-dev/`:
  - `campaign.json` (session ids);
  - `truth_dev.json` and `truth_rechecks_2026-10-22.json`;
  - `gates_comparison_v6_vs_classic_vs_human.csv`;
  - `rescore.py`.
- **Pre-registered bars on the rechecked truth.** v2 passes four: MAE not worse
  than v1, 0.4 or more off <= 20 %, accepted MAE <= 0.20 at 50 % coverage
  (0.193), and review gates farther than accepted. It fails three:
  - **spread** <= 0.25: 0.288 (v1 fails it too, at 0.252);
  - **packets** <= 2.2 a marker: 2.63;
  - **no marker** more than 0.30 worse than v1: LSP11761 CD163 at +0.39, not
    rechecked.

## 4. Where it fails

Ranked by how much error each failure explains, with the evidence for each.

**F1. The reader's own standard per marker sets the ceiling, and the engine
cannot see it.**
- **What happens:** the posterior only sees one run's reads by one reader.
  When the reader is consistently stricter or more lenient than the person on
  a marker, every run agrees with every other and all of them are wrong.
- **Examples:**
  - LSP11361 SOX10: 5.49 in all three runs against 4.00 (the person later
    accepted 4.00 to 5.49).
  - LSP11321 Ecad: 6.66 in all three against 6.25, the same direction as
    lsp11385_2's Ecad (+0.56).
  - LSP11321 FOXP3: 7.30 in all three, above the person's highest acceptable
    gate of 6.99.
- **Calibration:** P(within 0.2) is not calibrated. Units at P >= 0.9 were
  within 0.2 for 51 % (62 % on the rechecked truth); units below 0.5 were
  within for 53 % (68 %).
- **The reader audit** (`tools/bench_gates/reader_audit.py`) showed blind
  Opus near-gate labels at chance against the person's labels on lsp
  (balanced accuracy 0.49 to 0.54), and 0.61 to 0.69 on CRC. Opus is
  self-consistent on identical panels (0 flips on 305 cells), so this is a
  standard, not noise.
- **Not the cause:** the controller. Replays show the controller finds the
  reader's gate.

**F2. Run-to-run spread is 0.29, above the 0.25 bar.**
- **Resampling within a run** explains about 40 % of the variance (replay on
  the stored reads).
- **The rest is path dependence:**
  - which looks a run took, and where;
  - partner gates decided earlier, which change the lattice and the prior;
  - reader differences between conversations, which shift the abstention rate
    from 44 % to 58 % on the same panels.
- **Pooling helps:** pooling three runs' reads cut lsp11385_2's spread from
  0.34 to 0.19.
- **For scale:** the person's own regate of lsp11385_2 moved their gates by
  0.28 on average.

**F3. Half the reads are `uncertain`.** The `uncertain` share is 0.48 in E2,
mostly in crowded tissue: dense immune aggregates, packed tumour nests.
- **Cost:** it drives the cost (2.6 packets a marker) and the `unreadable` and
  `looks_uninformative` closes, so two thirds of markers end in review.
- **Bias:** the shares lean toward isolated cells, which may not represent
  the population. The person's disagreements with any reader are 1.3 to 3.5
  times higher in dense tissue.

**F4. Failed markers are gated, not failed.**
- **The case:** LSP11761 PD1 has no positive cells; its bright regions are
  tissue folds. Both engines wrote about 7.7. One v2 run accepted 8.65 at low
  confidence.
- **What the readers saw and said:** they described haze and an edge band, but
  the whole-image check answered `cannot_tell` rather than naming an artifact.
- **No QC:** the image had no QC run, and the session warned of this. Since
  2026-10-22 v2 runs basic QC on such an image first (see "Artifacts and the
  display window" below); whether it catches these folds is not yet measured.
- **What the person expects:** the whole-slide view should catch it and fail
  the marker.
- **The absence check** (shared with v1) is off by default: on held-out images
  9 of its 17 closes were real populations.

**F5. Dim real populations are read as a neighbour's light.**
- **Examples:** dim tumour nuclei beside bright ones (SOX10); dim myeloid CD4
  next to bright T cells.
- **The person's convention:** include the dimmest cell type a marker is
  truly on, and stop where false positives start rising steeply. That is not
  the reader's 50 % own-stain crossing.
- **Status:** the guide's partner sentence was rewritten so partners are
  context, never a decider; that fixed one mechanism. The dim-population
  standard is still the reader's.

**F6. The display window changes the reader more than the text does.**
- **What helps where:** a brighter window lifts lsp's near-gate accuracy (from
  0.49–0.54 to 0.60–0.64). On IMC (0.61 to 0.55) and CODEX-LN (0.69 to 0.66)
  it makes things worse.
- **Per-marker or per-image rules:** neither can be learned from 4 label sets.
  The best per-marker rule gained about 1 %, inside the noise. Per-image there
  were 4 images with one gain.
- **Text and model:** old and new partner text made no difference. Sonnet is
  more lenient than Opus on lsp (+0.37).

**Artifacts and the display window (2026-10-22).** The window a cell panel is
drawn at is measured once per marker per image from its cells: black from the
30th–50th percentile band, the bright end from 16 cells of the 97th–99.5th.
Cells QC excludes are never used. Without QC an artifact brighter than the real
positives fills that bright band once it covers about 1–2 % of cells:
- **Synthetic:** a fold twice as bright over 2 % of a scene lifted every
  marker's white 2.1–2.3× and drew real positives at 0.12–0.31 instead of
  0.40–0.75. The vision contrast check cannot undo it: its grid shows the
  cells nearest that same bright reference, and its brightest column is 1.6×.
- **Tried and rejected: a cell-table screen** (cells bright in 3 or more
  consecutive channels, the person's cyclic-imaging idea, with a spatial patch
  condition). Clean on synthetic tables, but on real ones it flagged 6–27 % of
  cells: on lsp11385 a dense T-cell infiltrate, because panels place related
  markers side by side (CD45, Ki67, CD3e; PDL1, PD1, CD4, FOXP3), and it would
  have drawn immune markers 20–50 % too bright.
- **Built instead, on pixels: the Artifact Detector's cycle rule**
  (`artifacts.cycle_hits`). Where QC knows the cycles (`cycles.resolved`, each
  2–20 channels; otherwise the most-channels rule alone, as before), a place is
  a fold seed when a run of consecutive cycles has half its markers raised
  and its own nuclear stain differs from the median of every cycle's there.
  Nuclei do not change between cycles; cells really bright in one cycle's
  markers keep the same nuclei, so the lsp11385 infiltrate is not flagged.
  A bright one-cycle artifact over 12 % of a synthetic image drew that cycle's
  marker at 2.6–2.7× its window; after basic QC, 1.00×. QC bench unchanged.
- **Basic QC (`run_basic_qc`, gating option `basic_qc`, on for v2):** on an
  image with no QC result the bulk pass runs the detector and DNA retention
  before calibrating, with no model calls, writes the objects scoring 0.7 or
  more as automatic, unapproved regions in a `basic` result, and the cells
  inside are left out everywhere. Weaker objects are held back: on lsp11385
  the most-channels rule scores the epidermis (the Ecad and SOX10 population)
  0.51 as a fold. A full QC session reviews and supersedes it.
- **Not caught:** an artifact raised in a cycle's markers but not in its
  nuclear stain, and folds present in every cycle that cover under half the
  channels.

**F7. The validation base is thin.**
- **What was measured:** four dev images plus lsp11385_2, all multiplexed
  immunofluorescence (PCA melanoma and p193 colon).
- **Not run yet:** the 12 held-out PCA images (E3, run once only, frozen).
- **Not available:** non-LSP hand gates for IMC, CODEX-LN and CRC.
- **Not done:** a blind re-gate by the person, which would set the spread band.
- **Defaults brought to what was measured (2026-10-22).** The campaign ran
  with `display_check` off, `classifier` off, combined Opus workers and
  propose mode. Since then:
  - `display_check` left out is `off` with v2 (`vision` with v1), because the
    cell panels are drawn at the windows the check chooses and the window
    moves the reader (F6). An image that already had auto contrast keeps
    its choice either way.
  - Cell panels are the `threshold_evaluation` task, not `image_inspection`,
    so they go to the model that chooses gates (Opus in the campaign).
  - `classifier: "layer"` stays the default. It runs after a gate is written
    and never moves it, so v2's gates are the same with it on or off.

  - `basic_qc` is on with v2: an image with no QC gets QC's model-free checks
    first (see "Artifacts and the display window").

  Still never run live with v2: the classifier layer, basic QC, dataset scope, `tiles`,
  and whatever model the Plexora AI admin page routes `threshold_evaluation`
  to for the app's own runs. Run one live session with the defaults before
  relying on them.

**F8. Operational traps found during the campaign.**
- **One table per node:** a data node holds one cell table at a time.
  Concurrent sessions on different node images break each other
  (`had not loaded table`).
- **A reconnect strands a separate MCP process.** The new node address is only
  noticed in the process that reconnected. A separate `plexora mcp serve`
  keeps the old port in two caches keyed by project, not by address: the
  AgentSession table cache and `source_image.SHELF`.
  - Workaround: load two local tables and render four tiny local regions, then
    resume the bulk job.
  - The fix is not written (section 6).

## 5. Tried and not adopted

So nobody repeats them. Numbers are in CANDIDATES_PLAN.md.

| idea | result |
|---|---|
| A resolving plateau member leads, not the one nearest the prior | Not better on lsp11385_2 (MAE 0.235 to 0.222, spread up), on the bench, or on three dev images (0.239 / 0.270 / 0.394 to 0.246 / 0.282 / 0.393) |
| A global asymmetric cost (weight false negatives) | Trades markers; mean flat (kappa 2: CD4 better, CD45 and PD1 worse) |
| Symmetric shrinkage of interval shares | Cannot change a leader: a Beta(a, a) mean never crosses one half |
| `split_at_close` (cut on reads in hand when out of looks) | Few reads per part follow reader noise; off |
| Wilson test per rival (v5) | Exact ties never fire; the posterior rule replaced it |
| Deterministic fallback gate (Otsu, scored start, mixture) | None is good on held-out: 0.37 / 0.46 / 0.51 |
| Per-marker offsets | Banned by the rules; leave-one-out offsets on PCA gave 0.34 to 0.45 |
| Brighter display window everywhere | Helps lsp, hurts IMC and CODEX-LN |
| Per-marker or per-image window rule | Not learnable from 4 label sets (+1 %, noise) |
| Wider field around each cell (36 µm) | Worse everywhere (lsp 0.39) |
| Conditional gates, partner revisits, saturation stops, fibrous shape detector | Dropped on stored v1 records: no error separation |
| Neighbour-referenced contrast (own − brightest touching neighbour; table or centroid-disk) as a gate, a plateau tie-break, a review check or a reader of uncertain cells (2026-11-23, `bench/PIXEL_EVIDENCE.md`) | Separates own from spill-lit near-gate cells on four platforms (AUC 0.69-0.84), but marks spill, not positives: clustered positives are darker than their brightest neighbour. Gate 0.98 / 0.62 vs the scored start 0.35 / 0.39 (lsp11385_2 / p193_2); tie-break and uncertain-to-contrast worse than the reads |
| Spill-controlled exclusive background as a "gate too low" check (2026-11-23) | Right in direction 32 of 42 fires on lsp11385_2 but over 4 markers only (Ecad wrong by 0.9); 0 of 2 on p193_2 |
| A deterministic prior to pick among plateau members (background ceiling, Otsu, onset, scored start; 2026-11-23) | Each wins on one image and loses on the other; the oracle member would cut 0.26 → 0.16 and 0.35 → 0.21, so the gain is there, but only reads find it |
| Naming which gate a panel-screen conflict belongs to: per-cell position against background, cost to resolve, neighbour spill, crosstalk, class transfer, one population enough (v6 screen rule "v4"; 2026-12-02, GATING_V6_ATTRIBUTION_PLAN.md sections 9–10) | Synthetic recall 79 % of observable cases (bar 90 %). lsp11385 false alarms at the person's gates 10 of 33 against VERSION 3's 1, with SOX9 and NGFR back; two-gate recall 33 % (bar 70 %). Deleted |
| A gate look that adds 24 cells just below the gate and a "too high" answer (2026-12-02) | On the two LSP35766A cases with clean reads (CD3E right, CD11b too high), all reads wrong; "too low" also said of CD4. The `screen_check` look fails the same cases |
| Gate against gate, the same fields under both gates (2026-12-02, GATING_V6_ATTRIBUTION_PLAN.md 10.5–10.6) | lsp11385, 64 cases: 77 % of agreed picks right (bar 80 %); the person's right gate moved in 22 % (bar 5 %). Readers keep a right gate against one 0.5 lower 29 of 30 times, but take one 0.5 higher 13 of 30 times. Different fields: 78 %, worse on LSP35766A (3 of 5 against 5 of 5) |
| Gate against gate with a brighter, gate-relative display (W) and with a dynamic-radius rolling ball on top (R; radius from stained-cell centroids) (2026-12-02, plan 10.7) | lsp11385: W 76 %, R 75 % agreed-right (S 77 %); right gate moved 20 % / 22 %. The bias flips: gates 0.5 higher taken 7 / 8 of 30 (S 13), gates 0.5 lower taken 6 / 6 (S 1). LSP35766A 7 cases: W 4, R 5, S 6 right. The display window decides what looks stained; the ball removes little haze here (median under 1 % of the display). Ball on DNA too: no change |
| Gate against gate with a display that does not exaggerate noise (Q: speckle filtered, black at the negatives' background, their speckle at most 15 %, rolling ball) (2026-12-02, plan 10.8) | lsp11385 75 % agreed-right, right gate moved 22 % (S 77 % / 22 %); fixes SMA, LAG3, CD11c, CD4, NGFR, breaks PDL1, PD1, PCNA. Four displays all land at 75–77 %: the display moves which errors happen, not how many. Six cases move under every display (TIM3, GZMB, CXCL10, MART1, CD8a up; CD20 down) |
| Gate against gate with better backgrounds and brightness: C (haze both the ball and a nuclear-core estimate see), Z (C plus a per-marker tone curve), K (leak-corrected compartment background with a 64 µm opening, nuclei normalised) (2026-12-02, plan 10.9–10.10) | lsp11385 74 % / 74 % / 75 % agreed-right, 23 % / 23 % / 22 % moved; LSP35766A 5 of 7 each. Seven displays all at 74–77 %. Post hoc: moving only when S and K agree gives 84 % right and 11 % moved (S+W+Q+K: 86 %, 8 %); untested on a fresh image |
| Single-cell crops on CD8a: 16 µm tiles of clear, borderline and negative cells on one sheet, readers list the expressing ones (2026-12-02, plan 10.11 A) | logistic cut 6.82 against the person's 6.32 (fails); the person's own calls on 24 cells agree with the readers on 9 of 23 — the readers treat a border shared with a bright CD8 cell as spill, and the person's real cells are the ones in clusters |
| Two-display rule (move only when S and K agree), fresh draw (2026-12-02, plan 10.11 B) | lsp11385 49 of 64 decided, 79.6 % right, 16 % moved (bar ≤ 0.6 × S's 22 % and ≥ 80 %: fails); half the moves repeat across draws, so voting over displays or fields cannot reach 5 % |
| Prompt P2: contact with a bright cell is not spill (2026-12-02, plan 10.12) | lsp11385 124 held-out case reads: 77.3 % agreed-right, 20.2 % moved against the old prompt's 76.7 % / 21.8 % (bar ≤ 0.6×: fails); trades high-gate moves (24→17) for low-gate ones (3→8); CD8a cells 11 of 23 with the person (old 9), calling 21 of 23 expressing |
| Prompt variants V3–V6 and the person's labelled cells as examples, CD8a (2026-12-02, plan 10.13) | agreement with the person's 23 cell calls: V3 9, V4 7, V5 10, V6 9 (pass 16; none went on to the held-out test); labelled examples, cross-validated, 11 of 23 (bar 18); readers asked to state the expert's standard restated their own spill prior; gate-level CD8a picks unchanged |
| Local haze taken out of every look, and "contact is not spill" in the engine's own reading guide, run in v5 on LSP35766A (2026-12-02, plan 10.14) | markers right of 7: B0 3, B0b 2, contact 3, haze 2, both 3 (bar: both beats each baseline by 2); Ecadherin, CD11c, panCK and CD19 wrong in every arm, with no failed-stain close; own_stain 16–20 % and uncertain 39–44 % of cell labels in every arm; code deleted |

## 6. Opportunities

Ordered by expected value per unit of cost. Each says how to test it.

1. **Calibrate P(within 0.2) on the E2 records.** There are 171 units with
   reads.
   - Use `tools/bench_gates/calibrate.py` and check reliability on held-out.
   - It costs no model calls and makes the confidence honest.
   - It cannot move a gate, and it cannot see F1's bias. Report the fitted
     rates beside the review note.
2. **Make failed-marker detection part of the default path (F4).**
   - Run QC first, or warn harder when an image has no QC; folds are what QC
     detects.
   - Look at why the whole-image packet for LSP11761 PD1 read `cannot_tell`.
   - Test a whole-image question that names folds and edge bands explicitly.
   - Bench: the dev images' failed markers, plus a synthetic fold scene.
3. **Pool reads across readers or runs on the plateau cells (F2).**
   - Within "never averaged", the allowed form is more reads into the same
     posterior, never two gates averaged.
   - Pooling three runs cut spread 0.34 to 0.19 on lsp11385_2.
   - A cheaper variant: put only the cells that decide a review marker to a
     fresh conversation.
   - Measure spread and cost together; the bar is 0.25 and 2.2 packets.
4. **Crowded cells (F3).** Two options:
   - **Re-show uncertain cells at a larger crop.** This touches "a cell is
     never shown twice", so it is the person's call (plan question 1). Test it
     on the labelled contested cells first.
   - **Use table features as evidence in crowded strata.**
     `value_over_neighbours` and `neighbour_max` already exist, and pixel
     features beat the eye there (83 % on contested cells). The classifier is
     the natural carrier, as a discrepancy detector that never moves the gate.
5. **Score against ranges, and measure the human band.** The person's rechecks
   are ranges, and their own gates move 0.21. Ask for the blind re-gate (plan
   question 3) to set the spread bar. Use range truth in `score_gap.py`; it is
   in `rescore.py` today, not in the scorer.
6. **Guide text for dim populations (F5).** Test on the labelled cells per
   marker class, with multi-lineage markers like CD4 broken out. Change the
   text only if per-cell balanced accuracy does not drop on any class in any
   of the four label sets.
7. **Cost (F3, section 3).** The panel task is `threshold_evaluation` (effort
   high) since 2026-10-22; it was `image_inspection` (effort medium) before.
   - If a cheaper model matched Opus per cell, the loop would cost far less.
     The reader audit found Sonnet lenient on lsp, so validate per marker class
     before routing.
   - Earlier `looks_uninformative` closes save looks. Set `voi_epsilon` on the
     synthetic bench only.
8. **Fix the operational bugs (F8).**
   - `nodes.address_generation` should notice another process's reconnect:
     compare the endpoint and token in nodes.json, or re-resolve on a refused
     connection.
   - A node could hold more than one table.
   - Both block running campaigns unattended.

## 7. How to run things

| task | how |
|---|---|
| unit tests | `PYTHONPATH=.:../spatialagents/src pytest tests/test_gating_hypotheses.py tests/test_autogate_units.py tests/test_gating_panel_replay.py`. A worktree lacks `client/node_modules`, so ignore JS-probe failures |
| offline bench, paired arms | `tools/bench_gates/bench_v6.py` (synthetic scenes, `noisy:P:U:L` reader) |
| one scene traced | `tools/bench_gates/trace_scene.py` |
| replay the decision on stored sessions | `tools/bench_gates/replay_v6.py TRUTH IMAGE SESSION...` (`--set leader=resolving`, `--common-prior`) |
| score sessions | `tools/bench_gates/score_gap.py --truth T.json ARM=GLOB ... --baseline v1arm --oracle` |
| live campaign | `tools/bench_gates/run_arms.py` (arms `v1`, `v2`, `candidates_2`; records under `docs/internal/bench/campaigns/`) |
| reader audit on labelled cells | `tools/bench_gates/reader_audit.py render / briefs / score`. Labelled sets are gitignored under `docs/internal/bench/runs/` |
| live, by hand | `gating_session_start` with `engine` (default v2), `mode: "propose"`, then the `gate-packets` workers; for a node image see the operations notes in CANDIDATES_PLAN.md (E2) |

Live runs go in propose mode only, and benches use scratch data roots, never a
user's install. Never choose a constant on an LSP image.
