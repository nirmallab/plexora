# How a session places, grades and writes gates

For skills gate-image and gate-review: what to know to explain a result or
report it. None of it is asked of a reader.

## Which channels are gated

- **Never a structural channel**: a nuclear counterstain or an
  autofluorescence or blank channel, recognised by name pattern, is listed in
  `skipped_markers` and never gated, not even when named in `markers`. Do not
  report them as failures.
- **Always a continuously expressed marker** (`binary` false: `HLA-ABC`,
  `B2M`, `PD-L1`): gated where expression rises out of background, never
  skipped.
- A marker with no image channel is gated from its numbers alone, at capped
  confidence.

## Where a look starts: scored candidates

Before a marker's first look the session scores candidate thresholds on the
numbers and the biology (see the gate's provenance) and starts from the
proposal, `score`: the Auto mixture gate `gmm`; `onset`, where background
stops explaining the cells (local false-discovery rate below
{{scoring.onset_percent}}%); `ceiling`, the background peak plus
{{scoring.ceiling_sd}} core sds; `bio:<partner>`, where a subset or
co-expressed partner's share has done most of its rise (`robust` false when it
only follows the partner's own gate); `anti:<partner>` for an exclusive one;
`sens:<partner>`, the {{scoring.sens_percent}}th percentile among a subset
marker's positives. The strictest robust partner curve leads. The numbers
choose where to look; the cells decide. `score_gate_candidates` shows the
same scoring for one marker against the partners gated now.

## Reliable references only

Each gate earns a grade as evidence; a failed one is never used, and a low
one only when nothing better exists. A parent whose own distribution is weak
waits for its children (`defer_parents`). A marker that leaned on a reference
which later failed carries `stood_on_failed`: say so in the report.

## The default engine, `v6`

Engine `v6` decides every marker as `v5` does, then screens the panel
(below). With either (on one image the same as `v3`, first called candidates,
then `v2`; across a dataset it runs once per group, gating/dataset) the candidate gates are competing
hypotheses. Each
look is a `cell_panel`: numbered cells from the disputed intervals, shuffled,
no value, call or gate shown; the reader labels every cell (`own_stain`,
`not_own_stain`, `uncertain`, `artifact`), never a gate or a direction. Code
scores each candidate by the cells it would get wrong, as a probability that
it is the best gate given the reads; the leader is the likeliest candidate
nearest the scored start, and it resolves when the best gate is very likely
within the tolerance of it. Else another panel, aimed at the cells that
could change that, up to `panel_looks`; or review with a stated reason, which
names the gates the reads still leave and how likely each is -- including
when another look could not settle it (`looks_uninformative`), and at the
start when own stain was read about as often at every value (`flat_reads`:
the value does not separate it). `artifact` -- a haze across the field
among them -- is no vote either, though with `uncertain` it counts towards
most cells unreadable (`unreadable`). `uncertain`
is never a vote: a marker whose crowded cells cannot be read may resolve on
its isolated cells alone, and says so. A state marker with carriers gated in
the run (`PD-1`: the T cells) starts at the median of its scored start, the
Auto gate and its split inside each carrier, when that split holds on
cleaning out the lineages the carrier excludes and on drawing the cells
again, and is not found as well in a lineage the marker excludes (then it
is the channel's background); its panels add two carrier
cells below every candidate and two clear positives (carrier cells standing
above their neighbours). A panel whose reader calls both clear positives
unstained, after reading stain somewhere, is discarded and drawn again --
two discarded panels close the marker. The gate written is always one of the candidates and
passes the same whole-image checks; a gate that fails one is never accepted
(below). A panel draws one expected partner beside each cell, or, for a
marker with none, a supporting one (`supporting CD163` for `IBA1`: a
lineage inside the marker's positives): lit, it supports the cell's own stain; dark,
it says nothing, and it never counts against a cell or moves a gate. A
slot with no partner is never black: the expected one shows the marker
alone with the cell's outline, the not-expected one the marker and nuclei
over a wider field. Ownership is read at the outline for every marker. A
look on an image whose outlines came from another platform, or whose looks
keep naming `segmentation`, carries a `segmentation` note saying the outlines
are approximate. A marker whose stain QC finds off the compartment the
graph names on this image -- a nuclear stain that does not fill the nuclei --
carries a compartment note: the readers judge the cell's stain where it sits
rather than reject it for missing the nucleus, and the marker stays for
review, never failed on that alone. A
marker that closes for review is written at the candidate its reads make
likeliest, not the one nearest its start.
A conditional gate (a `within` answer of engine
`v1`) or a marker with no candidates gets `v1` looks, whose reading comes with
the packet.

Once every marker has closed, `v6` screens the panel: each written gate is
judged against the panel's other gates from the numbers alone -- the clear
positives of an exclusive partner it calls, a subset or parent it does not
nest with, a positive reference it leaves out, a stain that does not separate.
A gate with two independent pieces of evidence against it is flagged: its
unit carries `screen` (`direction`, `suspected`, `why`), the status lists the
flagged markers first (`review_order`), and the flag is the first line of the
marker's review. Nothing is reopened, and no gate, state or confidence
changes; an accepted gate can be flagged too. Give the user each flagged
marker as one to look at, with its `why`, never as a wrong gate.

## How a marker ends, and what is written

- In `apply` mode each decided gate is written to Plexora's gating state as a
  child receipt of the session; `gating_session_finish` with
  `action: "rollback"` undoes them all. `reset_gates` puts a project's gates
  back at full range (locked ones stay); `undo_operation` reverses it.
- Every gated marker ends with a value. A unit that stops short ends
  `manual_review_recommended`, written at the best the evidence reached and
  tagged `needs_review`; none is accepted because it ran out of looks.
- A gate is never accepted against the last direction a look gave.
- A gate that fails its own whole-image checks is written there for review,
  never accepted.
- A marker about to close for review whose looks read almost no cell as
  carrying its own stain -- a look calling half its cells `artifact`, or
  most cells `uncertain` or `artifact` with a stain artifact named -- is
  shown on the whole image first, once: `technical_failure` or
  `no_positive_population` closes it so (the absence regions first, when
  the session checks absence); any other answer makes the review close, its
  reason saying what the check said.
- `technically_failed` and `no_positive_population` markers are written at
  the column's maximum, the reason kept beside the gate.
- Locked and approved gates are never written; hand-set gates are kept unless
  `overwrite_manual: true`; a gate the user changes during the session wins.
- Confidence comes from a fixed rule over the numbers and the answers.
- A classifier layer beside a gate decides only once the user adopts it
  (gate-review).
- `gating_report` lists per marker the final gate, the Auto proposal, the
  tier, the confidence, the flags and the decisions; `get_all_gates` shows
  each gate's method; `export_gates` writes CSV files. Status `models`
  (`detail: "full"`) shows which model answered each task when the user's
  models file splits the work.
- A bulk pass a restart stopped resumes at the next `gating_next`
  (`gating_session_status` `bulk` says when it is not running).
- A packet's `mirror` says whether the open viewer shows the same thing;
  `viewer_not_available` while mirroring: the session goes on headless.
