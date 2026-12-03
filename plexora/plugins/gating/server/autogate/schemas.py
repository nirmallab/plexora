"""The vocabulary automatic gating speaks: versions, classes, strata, flags.

The evidence itself travels as plain JSON-safe dicts -- it is produced by table
operations, which must survive `json.dumps` to run on a data node -- and this
module fixes the names those dicts use, so the engine, the answer models, the
tools, the skills and the tests all spell a class, a state or a flag the same
way. Every other module derives its tuples and Literals from these; nothing
restates them (tests/test_ai_skills.py checks the skills against them).
"""

from __future__ import annotations

#: Bumped whenever a profile's numbers change meaning; part of every cache key.
PROFILE_VERSION = "6"

#: What a marker's distribution looks like, first match wins (see profile.classify).
CLASSES = ("degenerate", "saturated", "unimodal", "bimodal", "weakly_bimodal",
           "long_tail", "continuous")

#: Tiers of decision, cheapest first.
TIERS = ("T1", "T2", "T3", "T4", "T5")

#: Cells are sampled by where they sit relative to the gate, in the fit's space.
STRATA = ("clear_negative", "low_background", "just_below", "borderline", "just_above",
          "moderate_positive", "strong_positive", "extreme")

#: A technical flag that on its own sends a marker to confirmation.
HARD_FLAGS = ("saturated", "empty_channel", "illumination_gradient", "no_values")

#: Flags that lower confidence but decide nothing alone.
#: `weak_signal` is here, not above: CyCIF mean intensities carry a high
#: background, and a real stain (E-cadherin tracing every gland) routinely sits
#: under 2x it in linear units.
SOFT_FLAGS = ("weak_signal", "pileup", "size_correlated", "nuclear_bleed", "edge_enriched",
              "edge_depleted", "near_zero_plane", "spatially_clustered",
              "isolated_positives", "log_ambiguous", "no_image_channel", "sparse",
              "estimators_disagree", "unstable_fit",
              # What the contrast check saw (`SessionOptions.observations`):
              # most of the brightest cells' stain was debris, not theirs; the
              # stain was not the pattern the marker's compartment has.
              "bright_artifacts", "observed_off_pattern")

#: Artifacts an agent may name when it looks at the cells.
ARTIFACTS = ("image_quality", "segmentation", "saturation", "bleedthrough",
             "autofluorescence", "tissue_fold", "uneven_staining", "edge")

#: Terminal states of one marker in a run.
TERMINAL_STATES = ("accepted", "accepted_low_confidence", "manual_review_recommended",
                   "technically_failed", "no_positive_population", "not_binary",
                   "insufficient_information",
                   "skipped_locked", "skipped_excluded", "skipped_manual", "skipped_no_marker",
                   "skipped_no_channel",
                   # An auto-contrast run's marker (`purpose: contrast`): its
                   # brightness settled, no gate decided or written.
                   "display_set")

#: The states `gating_qc` lists for a person to look at.
REVIEW_STATES = ("manual_review_recommended", "accepted_low_confidence", "technically_failed",
                 "no_positive_population", "not_binary", "insufficient_information")

#: The terminal states whose gate was accepted.
ACCEPTED_STATES = ("accepted", "accepted_low_confidence")

#: The terminal states whose gate is written empty -- low == high at the
#: column's maximum, so no cell reads positive: a failed stain, or a stain
#: that worked in an image with no positive cell.
EMPTY_GATE_STATES = ("technically_failed", "no_positive_population")
#: Closed for review, and written all the same at the best gate reached,
#: tagged `needs_review`: automatic gating leaves no gated marker without a
#: value.
REVIEW_WRITE_STATES = ("manual_review_recommended", "not_binary", "insufficient_information")

#: The terminal states that write a gate (apply mode, or a propose-mode commit).
WRITTEN_STATES = ACCEPTED_STATES + EMPTY_GATE_STATES + REVIEW_WRITE_STATES

#: The terminal states that skipped the marker without deciding it.
SKIPPED_STATES = tuple(s for s in TERMINAL_STATES if s.startswith("skipped_"))

#: A marker waiting on something: the audit sheet, a look, a check.
#: `awaiting_replan`: a marker held for the planning task's `replan` answer.
WAITING_STATES = ("awaiting_stain", "accepted_t1", "qc_confirm", "awaiting_absence",
                  "awaiting_t2",
                  "awaiting_t3", "awaiting_t4", "awaiting_panel",
                  "awaiting_regression", "regression_confirm", "transfer_check",
                  "awaiting_replan")

#: Before any decision: not profiled yet, or (a dataset) waiting for the
#: reference, or (engine v4) for its group's decision (`groups`).
OPEN_STATES = ("pending", "transfer_pending", "group_pending")

#: A session's own states; the last four end it. `needs_setup` waits on the
#: user (which expression matrix to gate) before the bulk pass may start.
SESSION_STATES = ("created", "needs_setup", "bulk_running", "deciding", "done", "cancelled",
                  "rolled_back", "failed")
FINISHED_STATES = ("done", "cancelled", "rolled_back", "failed")

#: What `gating_next` answers, besides a finished session's own state.
NEXT_STATES = ("decision", "needs_setup", "bulk_running", "decided", "paused", "stopped")

#: Packet kinds, partitioned by what they are for (a test checks the union is
#: every packet builder): set-up before any marker (the ones that wait on the
#: user first), looks at a marker's cells, and whole-image checks.
USER_SETUP_KINDS = ("expression_setup",)
#: `pixel_setup` (what one pixel is worth, for an image that does not say) is
#: set-up too, but the agent answers it from its own look, and the bulk pass
#: runs meanwhile: profiling needs no pixel size, only the pictures do.
#: `display_setup` (how bright each marker is drawn, chosen on a contrast
#: grid -- `agent/evidence/display_grid.py`) comes after the panel context,
#: per image, before that image's first look: every later picture is drawn
#: with what it settles. `partner_review` (the planner's review of every
#: marker's partners for a stated tissue or disease, each batch asked twice:
#: `context.settle_review`) comes after the panel context too.
SETUP_KINDS = USER_SETUP_KINDS + ("pixel_setup", "marker_naming", "panel_context",
                                  "partner_review", "display_setup")
#: Re-planning after failures (`replan`): the planning task's, out alone,
#: and asked any time during the run -- not set-up, which comes first.
PLAN_KINDS = ("replan",)
LOOK_KINDS = ("t1_strip", "t2_confirm", "t3_biological", "t4_candidates", "cell_panel")
CHECK_KINDS = ("qc_confirm", "stain_check", "absence_check", "regression_confirm",
               "transfer_check")

#: What the agent is doing, as a viewer shows it (`engine.phase_for`).
PHASES = ("planning", "analyzing", "inspecting", "thinking", "validating", "waiting",
          "summarizing")

#: The `gating.session` events a viewer is told about (`_announce`).
SESSION_EVENTS = ("started", "control", "issued", "phase", "answered", "unit_closed",
                  "needs_setup", "limit_reached", "limit_answered", "finished", "report",
                  "display",
                  # A dataset session's images, each gating / profiling / done
                  # (`Engine.dataset_progress`): the viewer's image switcher.
                  "dataset_progress")

#: What the viewer's agent panel says the agent is doing, one line per packet
#: (`packets.narrate`): for the user watching, in the first person, never
#: the question put to the agent (that is the prompt, and stays with it).
#: Keys are `kind` or `kind:situation`; `{marker}`, `{partner}`,
#: `{references}` and `{n}` are filled in.
NARRATION = {
    "t2_confirm": "I'm evaluating {marker} expression across the tissue and at its current "
                  "threshold.",
    "t2_confirm:partner": "I'm evaluating {marker} across the tissue, using {partner} to "
                          "check which cells should carry it.",
    "t2_confirm:partner_exclusive": "I'm evaluating {marker} across the tissue, using "
                                    "{partner} to rule out cells that should not carry it.",
    "t2_confirm:tissue": "Reviewing {marker}'s tissue-scale pattern before judging the cells "
                         "at its threshold.",
    "t2_confirm:within": "Gating {marker} only among {partner}-positive cells, and checking "
                         "that threshold in the tissue.",
    "cell_panel": "Judging {marker} one cell at a time, from cells across its range in "
                  "random order, to choose among its candidate thresholds.",
    "t3_biological": "Adding {references} as a complementary marker to check where "
                     "{marker}-positive cells sit.",
    "t4_candidates:up": "The {marker} threshold calls too many cells positive; comparing the "
                        "cells between candidate thresholds above it.",
    "t4_candidates:down": "The {marker} threshold misses real positives; comparing the cells "
                          "between candidate thresholds below it.",
    "regression_confirm": "Checking whether the {marker} threshold is consistent across "
                          "representative tissue regions.",
    "qc_confirm": "Checking whether {marker} staining is real anywhere in the tissue.",
    "stain_check": "Reading the {marker} stain across scales and beside a partner marker, as "
                   "QC's stain check does.",
    "absence_check": "Looking for cells clearly positive for {marker} in six regions of the "
                     "tissue before trusting any threshold.",
    "t1_strip": "Reviewing {n} markers whose populations split cleanly, at a glance.",
    "transfer_check": "Checking that the {marker} threshold holds on the other images.",
    "marker_naming": "Working out the standard names of {n} markers the vocabulary does not "
                     "recognise.",
    "panel_context": "Reading the panel to learn which markers belong together.",
    "partner_review": "Checking which markers belong together in this sample's tissue and "
                      "disease.",
    "replan": "Re-planning the rest of the panel around the markers that failed.",
    "expression_setup": "Working out which expression values to gate on.",
    "pixel_setup": "Estimating this image's pixel size from the size of its nuclei.",
    "display_setup": "Choosing how bright to draw {n} markers, so the background shows as a "
                     "faint floor and each marker's structure stays visible.",
}

#: The caption under the evidence thumbnail in the panel, by image role.
EVIDENCE_LABELS = {
    "t2_collage": "Cells around the {marker} threshold",
    "t3_collage": "{marker} beside {references}",
    "flips_collage": "Cells between candidate {marker} thresholds",
    "panel_collage": "{marker} cells, numbered, in random order",
    "panel_plots": "{marker}: its distribution, and against a partner",
    "context_sheet": "{marker} across the tissue",
    "absence_regions": "{marker} in six regions, nothing marked",
    "strip": "Markers at their thresholds",
    "display_grid": "Markers at five brightnesses",
    "display_spread": "Bright and dim cells across the image",
}

#: What a session does when a marker reaches its allowance (looks, images,
#: candidate rounds) while the evidence still says to keep going. `ask`: the
#: marker waits while the user is asked in the viewer (and the calling agent
#: is told), the rest of the session goes on; `extend`: another allowance is
#: granted without asking, for automated runs; `stop`: the marker is flagged
#: for manual review at once. However the policy reads, a marker is never
#: accepted because it ran out: stopping short of a conclusion is always
#: `manual_review_recommended`, with the best gate reached written and
#: tagged `needs_review`. `max_extensions` bounds the extra allowances a marker can get.
LIMIT_POLICIES = ("ask", "extend", "stop")
LIMIT_DEFAULTS = {"on_limit": "ask", "max_extensions": 3}
#: The environment a command line sets them through (`plexora mcp serve
#: --gating-on-limit`, `plexora ai bench gating --on-limit`), so automated
#: runs do not stop on a viewer default.
LIMIT_ENV = {"on_limit": "PLEXORA_GATING_ON_LIMIT",
             "max_extensions": "PLEXORA_GATING_MAX_EXTENSIONS"}
#: What each limit is called where the user reads it.
LIMIT_WORDS = {"budget": "its allowance of looks for this marker",
               "rounds": "its rounds of candidate thresholds"}
LIMIT_DECISIONS = ("continue", "stop")

#: How a marker's compartment shapes the strategy. `image_led`: a cell mean
#: over a nuclear-dilated mask under-represents the stain, so a confident look
#: that a whole-image check agrees with outranks the distribution's shape
#: (`IMAGE_LED_RELAXED` stop capping confidence), and a DNA correlation is the
#: nucleus-based mask, never `nuclear_bleed`. `nuclear_bleed_expected`: a
#: marker correlated with the DNA channel is not flagged for it.
COMPARTMENT_POLICY = {
    "nuclear": {
        "image_led": False, "nuclear_bleed_expected": True,
        "patterns": ("nuclear", "punctate"),
        "reading": "a nuclear marker: the mask covers the stain, so the cell's value is a fair "
                   "summary; expect the stain inside the blue nucleus"},
    "nuclear_cytoplasmic": {
        "image_led": False, "nuclear_bleed_expected": True,
        "patterns": ("nuclear", "cytoplasmic", "diffuse", "punctate"),
        "reading": "nuclear and cytoplasmic: the mask covers most of the stain; expect it in "
                   "and around the nucleus"},
    "cytoplasmic": {
        "image_led": True, "nuclear_bleed_expected": False,
        "patterns": ("cytoplasmic", "membrane", "punctate", "diffuse"),
        "reading": "a cytoplasmic marker: a nucleus-based mask catches only part of the "
                   "stain, so a real positive can read lower than it looks; trust a clear "
                   "cytoplasmic ring or halo in the image over a borderline number"},
    "membrane": {
        "image_led": True, "nuclear_bleed_expected": False,
        "patterns": ("membrane", "cytoplasmic", "punctate"),
        "reading": "a membrane marker: a nucleus-based mask under-represents a ring at the "
                   "cell edge, so positives read lower than they look; trust a clear ring at "
                   "the outline over a borderline number, and judge the tissue pattern in the "
                   "fields first"},
    "extracellular": {
        "image_led": True, "nuclear_bleed_expected": False,
        "patterns": ("diffuse", "punctate", "membrane", "cytoplasmic"),
        "reading": "an extracellular marker: the stain lies between cells, so cell means are "
                   "a weak summary; judge the pattern in the fields and the whole image first"},
}

#: The soft flags an image-led marker's confident, checked look waives.
IMAGE_LED_RELAXED = ("unstable_fit", "estimators_disagree", "weak_signal", "log_ambiguous")

CONFIDENCE = ("high", "moderate", "low", "manual_review", "failed_qc")

#: How a session came by an image's pixel size, when the image states none:
#: the estimate looked right, the agent adjusted it by eye, or the user said.
#: Only `user_stated` is written to the project.
PIXEL_BASES = ("estimate_confirmed", "adjusted", "user_stated")

#: A session's pixel-size set-up, per image and overall.
PIXEL_STATES = ("pending", "applied", "asked", "unavailable")

#: A session's contrast check, per image and overall: `pending` (a grid is
#: still to go out), `applied` (every marker's brightness is settled),
#: `rule` (the session was asked not to check: the calibration's rule
#: stands), `off` (no contrast step at all: nothing asked, nothing shown),
#: `unavailable` (no calibration or no grid could be drawn).
DISPLAY_STATES = ("pending", "applied", "rule", "off", "unavailable")
#: How a check runs (`SessionOptions.display_check`): `vision` puts a grid
#: to the model for the markers no earlier check settled (none, when an
#: auto-contrast run already did: the step is skipped); `rule` keeps the
#: calibration's own window and shows the viewer every marker set by it;
#: `off` leaves the step out (the pictures still draw with the calibration).
DISPLAY_CHECKS = ("vision", "rule", "off")
#: What a session is for (`SessionOptions.purpose`): `gating` decides gates;
#: `contrast` is the auto-contrast module on its own -- set-up, calibration
#: and the contrast check, no marker profiled or gated.
PURPOSES = ("gating", "contrast")

#: What a marker's bright cells should show, by compartment: the words a
#: contrast check's row carries (`display_setup`), so the model judges the
#: structure that marker has -- not one rule for a ring and a nucleus.
STRUCTURE_WORDS = {
    "nuclear": "stain filling the nucleus, its texture (speckles, nucleoli) visible",
    "nuclear_cytoplasmic": "stain in and around the nucleus, both parts visible",
    "cytoplasmic": "a cytoplasmic halo around the blue nucleus, its edge and granules visible",
    "membrane": "a ring at the cell's outline, continuous or dotted, not a filled disc",
    "extracellular": "fibres or diffuse stain between cells, their shape visible",
}
STRUCTURE_DEFAULT = "the cell's own stained structure (a ring, a fill or granules) visible"
#: The few words drawn under a row's label on the grid.
STRUCTURE_SHORT = {"nuclear": "nuclear", "nuclear_cytoplasmic": "nuc+cyto",
                   "cytoplasmic": "cytoplasm", "membrane": "membrane",
                   "extracellular": "between cells"}

#: What an agent says about its own judgment: three words, each a fixed
#: number the confidence rule reads (`ENGINE`'s cut-points sit between them),
#: so the same judgment always lands in the same state -- never a float an
#: agent picks to the second decimal.
AI_CONFIDENCE = {"sure": 0.9, "fairly_sure": 0.65, "unsure": 0.3}

#: The one question every look asks, per collage row, about the cells around
#: the marked nucleus (their table centroid; a mask is never the cell). One
#: vocabulary for first looks, reference looks and looks at candidates; code
#: turns the words into a direction (`verdicts`):
#: `own_stain` -- stain touching the marked nucleus with no other nucleus in
#: it (a ring or halo around it, a fill inside it, cytoplasm hugging it);
#: `neighbour_only` -- stain in the tile, but around ANOTHER nucleus or apart
#: from this one; `unstained` -- nothing touches the nucleus; `mixed` -- the
#: row holds both kinds about evenly; `cannot_tell`.
ROW_VERDICTS = ("own_stain", "neighbour_only", "unstained", "mixed", "cannot_tell")

#: What a contrast check says it saw of a marker's stain (`display_setup`'s
#: `pattern_seen`), finer than a look's `PATTERNS`: fibres and dendrites are
#: shapes a gate's cell mean summarises badly.
OBSERVED_PATTERNS = ("membrane", "nuclear", "nuclear_speckled", "cytoplasmic", "granular",
                     "fibrous", "dendritic", "diffuse", "none")
#: Where the stain lies (`stain_location`): on the cells, between them, or both.
STAIN_LOCATIONS = ("on_cells", "between_cells", "mixed")
#: The kind of structure each observed pattern is (`diffuse` and `none` are
#: judged against nothing), and which kinds fit each compartment: a stain of
#: another kind is `observed_off_pattern`.
OBSERVED_KINDS = {"membrane": "membrane", "nuclear": "nuclear", "nuclear_speckled": "nuclear",
                  "cytoplasmic": "cytoplasmic", "granular": "cytoplasmic",
                  "fibrous": "fibrous", "dendritic": "fibrous"}
OBSERVED_FITS = {"nuclear": ("nuclear",),
                 "nuclear_cytoplasmic": ("nuclear", "cytoplasmic"),
                 "cytoplasmic": ("cytoplasmic", "membrane", "fibrous"),
                 "membrane": ("membrane", "cytoplasmic", "fibrous"),
                 "extracellular": ("fibrous", "membrane", "cytoplasmic")}
#: How a session uses what the contrast check saw (`SessionOptions.
#: observations`): `off` -- not at all (today's gating); `use` -- as evidence
#: in every look, a lower start where dim cells were seen stained, fields
#: away from bright debris, and doubts that cap confidence.
OBSERVATION_MODES = ("off", "use")
#: [cal] a finding needs at least this many tiles of the spread strip: dim
#: cells seen stained (of `display_grid.DIM_TILES`), bright cells seen as
#: debris (of `BRIGHT_TILES`).
OBSERVED_MIN = {"dim_stained": 2, "bright_artifact": 2}

#: `SessionOptions.vision_first` (experimental): on a marker whose
#: distribution says little (`WEAK_CLASSES`, estimators that disagree, an Auto
#: gate calling nearly every cell positive), the looks place the gate and the
#: distribution only offers points. The lattice gets rungs at these shares
#: of cells above (`lattice.rungs`)...
VISION_RUNGS = (0.40, 0.25, 0.15, 0.08, 0.03, 0.01)
#: ...and the first look starts at the dim cells the contrast check saw
#: stained, else at this rung.
VISION_START_SHARE = 0.15
#: The distribution classes that count as weak.
WEAK_CLASSES = ("continuous", "weakly_bimodal", "unimodal", "long_tail")
#: Whole-image checks that stand on the distribution (the mixture's band, the
#: distance from the Auto gate, resampling) or on where the positives lie
#: (clustered T or B cells): with vision first they do not fail a gate the
#: looks placed. Purity against partners, lineage and the prior still do.
VISION_IGNORED_CHECKS = ("guard_band", "delta_from_gmm", "flip_share", "spatial_tiles",
                         "edge_ratio")

#: What the stained cells look like (a first look's `pattern`). `none`: no
#: cell anywhere carries the stain. A pattern outside the compartment's
#: `COMPARTMENT_POLICY[...]["patterns"]` caps confidence; it never routes.
PATTERNS = ("membrane", "cytoplasmic", "nuclear", "diffuse", "punctate", "none",
            "cannot_tell")

#: [cal] the engine's own cut-points (`engine.ENGINE` is this dict).
ENGINE = {"t2_min_confidence": 0.6, "t4_rounds": 4, "strip_batch": 8,
          # markers per contrast-check grid (`display_setup`): rows of one sheet
          "display_batch": 8,
          "strip_cells": 6, "invalid_answers": 2,
          "high_ai": 0.75, "moderate_ai": 0.5, "delta_high": 0.5, "delta_moderate": 1.5,
          # a session's default ceiling: numbers, a look, a reference, candidates
          "max_tier_default": 4,
          # a partner pair this contradictory is listed for review by gating_qc
          "needs_review_contradiction": 0.5,
          # markers one delegated worker answers before handing back
          # (`plexora.ai.delegation`): each packet adds ~4.5k tokens of context
          # that every later call re-reads (live run lsp11385: 46k -> 480k over
          # 91 packets, 29.6M cache reads), against a worker's fixed start
          # (its brief, skill and guide); the cost per marker is flat from
          # three to six
          "markers_per_worker": 4}


#: What a session does with the Single Cell Classifier (`SessionOptions.classifier`,
#: `autogate/cellcalls.py`): nothing; a per-cell layer at each written gate
#: (never deciding the marker until the user adopts it); or that layer and,
#: once per marker, a look at the cells the classifier disagrees with the
#: gate on, which may move the gate either way.
CLASSIFIER_MODES = ("off", "layer", "check")

#: How a marker that needs a look is decided (`SessionOptions.engine`).
#: v1 (first called "classic"): the look at rows below, at and above the
#: gate, then the candidates beyond it. v3 (first called "candidates", then
#: "v2"): blind panels of single cells choose among the lattice's candidate
#: gates (`hypotheses`, whose decision rules carry their own revision,
#: `hypotheses.VERSION`). v4: v3 on one image; across a dataset, images
#: whose backgrounds align are gated as a group, one pooled decision per
#: group and marker (`groups`, docs/internal/GATING_ENGINE_V4.md).
#: v5 (2026-11-23): one engine for one image and for a dataset -- v4's
#: grouping across a dataset's images, v3 on one image (which v4 already
#: was), on hypotheses VERSION 8 and QC CELLS_VERSION 8 (the compartment
#: note). v3 and v4 stay selectable, so a stored session or a caller that
#: names one keeps it.
#: v6 (2026-12-02, the default since 2026-12-03,
#: docs/internal/GATING_ENGINE_V6_PLAN.md): v5, then the panel
#: screen once every marker has closed (`screen`): every gate checked against
#: the panel's other gates, and the suspects flagged at the head of the review
#: list, each with its evidence. Nothing is reopened, and no gate, state or
#: confidence changes. The check look that reopened suspects failed its bar
#: and was deleted (GATING_V6_ATTRIBUTION_PLAN.md 10.3, 10.15).
ENGINES = ("v1", "v3", "v4", "v5", "v6")
#: Which cell panels a second reader reads again (`SessionOptions.panel_rereads`,
#: `hypotheses` VERSION 9, 2026-11-23): those whose reading leaves candidates
#: farther apart than the tolerance, every one, or none.
REREAD_MODES = ("contested", "all", "off")
REREAD_DEFAULT = "contested"
#: Whole-image checks read again (`SessionOptions.check_rereads`,
#: `second_verdict`, 2026-11-23): every one, or none.
CHECK_REREAD_MODES = ("all", "off")
#: QC's stain check in automatic gating (`stain_link`): auto -- reuse a stored
#: verdict, else (one image) have it read; reuse -- never read; off. `reuse` by
#: default until the reads are benched live and routed at the gateway
#: (docs/internal/bench/runs/2026-11-23-qc-aware): a stored verdict costs
#: nothing, a read is a vision call per marker.
STAIN_CHECK_MODES = ("auto", "reuse", "off")
STAIN_CHECK_DEFAULT = "reuse"
CHECK_REREAD_DEFAULT = "all"
#: The engines whose looks are cell panels (`panel_engine`).
PANEL_ENGINES = ("v3", "v4", "v5", "v6")
#: The engines that gate a dataset's aligned images as groups (`groups`).
GROUP_ENGINES = ("v4", "v5", "v6")
#: The engines that screen the panel after its last close (`screen`).
SCREEN_ENGINES = ("v6",)
#: The engine of a session that names none: v6 for one image and for a
#: dataset since 2026-12-03 (v5 from 2026-11-23; before that v3, then called
#: v2, since 2026-10-22, after it tied v1 on four dev images,
#: docs/internal/GATING_ENGINE_V2.md; v4 for a dataset). v6 decides every
#: gate as v5 does and only adds the screen's flags.
DEFAULT_ENGINE = "v6"
DEFAULT_ENGINE_BY_SCOPE = {"project": "v6", "dataset": "v6"}
#: The engines' earlier names, accepted wherever an engine is named, so a
#: stored session or an older caller keeps the engine it was started with.
ENGINE_ALIASES = {"classic": "v1", "candidates": "v3", "v2": "v3"}


def engine_name(value) -> str:
    """The engine `value` names (`ENGINES`), an earlier name mapped to it."""
    return ENGINE_ALIASES.get(value, value)


def panel_engine(value) -> bool:
    """Whether engine `value` decides its looks with cell panels (v3-v5)."""
    return engine_name(value) in PANEL_ENGINES


def group_engine(value) -> bool:
    """Whether engine `value` gates a dataset's aligned images as groups (v4,
    v5); on one image either is v3."""
    return engine_name(value) in GROUP_ENGINES


def screen_engine(value) -> bool:
    """Whether engine `value` screens the panel once every marker closed (v6)."""
    return engine_name(value) in SCREEN_ENGINES


#: The contrast check (`DISPLAY_CHECKS`) of a session that names none, by
#: engine. v3 was measured without it (the 2026-10-22 dev campaign), and its
#: blind panels are drawn at the windows the check would choose, which the
#: reader audit found move its reader more than any wording does; v1 keeps
#: the check it has always run with; v4 to v6 are v3's.
DISPLAY_CHECK_DEFAULT = {"v1": "vision", "v3": "off", "v4": "off", "v5": "off", "v6": "off"}
#: Whether a session that names no `basic_qc` runs QC's model-free checks on
#: an image with no QC result before gating it, by engine: v3 to v6 do
#: (their windows, fits and panels then leave folds and debris out); v1
#: keeps what it always did.
BASIC_QC_DEFAULT = {"v1": False, "v3": True, "v4": True, "v5": True, "v6": True}

#: What a reader says about one cell of a panel (`answers.CellPanelAnswer`).
PANEL_LABELS = ("own_stain", "not_own_stain", "uncertain", "artifact")

#: How a classifier check's pairs are read (`cellcalls.confirms`), each an
#: arm of the p193 comparison (2026-10-19): `auto` -- `word` for a marker the
#: panel calls fibrous (the marker graph's `morphology`: smooth muscle, vessel
#: walls), `mixed` for the rest (the user's rule, after aSMA went to 30 %
#: positive on `mixed` while CD3E and CD8a reached the user's gates); `word` -- one row word per half,
#: the flagged half must read `own_stain`; `mixed` -- the same words, a
#: flagged half read `mixed` counts as stained (segmentation splits and merges
#: cells, so a half-stained row may be positives cut badly); `count` -- the
#: reader counts the cells in each half that carry their own stain.
CHECK_READINGS = ("auto", "word", "mixed", "count")

#: [cal] The classifier check (`cellcalls.check`). UNMEASURED: the first row
#: of candidates beside the gate on one side needs `min_cells` cells the
#: classifier calls the other way from the gate, `min_share` of that row's
#: cells, over `min_tiles` tiles; the look then shows at most `rows` rows,
#: each as two halves (flagged, and cells it agrees on), and each at least
#: `row_halves` half-bands wide (`signal.band_half`): the candidates next to a
#: gate can sit a hundredth apart, and a look confirming such a sliver moves
#: the gate by nothing (p193 CD11c 5.617 -> 5.61). Read by counts, a half
#: reads the classifier's way when at least `count_share` of its shown cells
#: do. A row is walked when the halves reading the way the gate would move
#: hold at least `row_share` of the row's cells (`cellcalls.confirms`):
#: replayed on lsp11385 and p193, 0.5 lost SOX9 and CD8a on rows 49.8 % and
#: 48.8 % flagged, 0.25 (`min_share`, the share that opens a check) lost none.
CLASSIFIER = {
    "band_halves": 2.0,
    "check": {"min_cells": 20, "min_share": 0.25, "min_tiles": 3, "rows": 2, "row_halves": 1.0,
              "count_share": 0.5, "row_share": 0.25},
    "measured": False,
}


def hard(flags) -> list:
    return [flag for flag in flags or () if flag in HARD_FLAGS]


def soft(flags) -> list:
    return [flag for flag in flags or () if flag not in HARD_FLAGS]
