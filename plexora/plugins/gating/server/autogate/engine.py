"""The gating session's state machine: every transition decided by code.

A session holds one unit per (image, marker). The bulk pass (`bulk.py`)
profiles every unit and settles what numbers can settle: a clean bimodal
marker is accepted on its GMM gate (T1) and queued for a batched audit strip;
a technically failed or excluded one is closed; everything else waits for a
look. `next_packet` then hands the agent ONE decision -- the next unit in
gating order that needs one -- and `apply_answer` validates the reply and moves
the unit on, deterministically (see `TRANSITIONS` in the module docstring of
each handler). Thresholds are never typed by the agent: it judges, picks among
candidates the server proposed, or flags artifacts.

Several readers may answer one session at once (`gating_next(parallel=N)`):
`ready_units` then says which decisions may go out beside the packets already
out. A marker waits until every partner it could be judged beside that comes
earlier in gating order -- and the partner it is gated `within` -- is
terminal; the set-up packets and the T1 audit strips go out alone. Each
packet keeps the fingerprint of the partner gates it was built on
(`ledger_fingerprint`), and an answer to one whose partners changed is
refused and the decision served again.

States of a unit:

    pending -> profiled -> accepted_t1 (awaiting the audit strip)
                        -> qc_confirm | awaiting_t2 | awaiting_t3 | awaiting_t4
                        -> awaiting_regression -> regression_confirm
    terminal: accepted | accepted_low_confidence | manual_review_recommended |
              technically_failed | no_positive_population | not_binary |
              insufficient_information |
              skipped_locked | skipped_excluded | skipped_manual | skipped_no_marker |
              skipped_no_channel (no image channel: never profiled, never written) |
              display_set (an auto-contrast run: brightness settled, never gated)

Writes happen only in `apply` mode, each one a child receipt of the session's
own operation (`<op>.<nnn>`) with an undo hint, plus a provenance row. A unit
that ends `technically_failed` or `no_positive_population` is written too, as
an empty gate at the column's maximum (`EMPTY_GATE_METHOD`), so every cell of
that marker reads negative and the reason is kept beside it.
"""

from __future__ import annotations

import hashlib
import json
import random

import numpy as np

from plexora.agent import cell_exclusions
from plexora.agent.sessions import budget as budgets
from plexora.agent.sessions.engine import BaseEngine, EngineContext
from plexora.agent.sessions.store import SessionStore
from plexora.plugins.gating.server import kept, model
from plexora.plugins.gating.server.autogate import answers as answer_models
from plexora.plugins.gating.server.autogate import profile as profmod
from plexora.plugins.gating.server.autogate import memo, schemas, tableops

KIND = "gating"

WAITING = schemas.WAITING_STATES
TERMINAL = schemas.TERMINAL_STATES

#: The packets a unit's budget pays for: looks. Confirmations -- a technical
#: check, a whole-image check of a chosen gate, a carried gate -- are bounded
#: by the state machine itself and never stop a unit short of its answer.
BUDGETED_KINDS = ("t2_confirm", "t3_biological", "t4_candidates", "cell_panel")

#: The packet kind each waiting state asks for.
ASKS = {"awaiting_stain": "stain_check", "qc_confirm": "qc_confirm",
        "awaiting_absence": "absence_check",
        "awaiting_t2": "t2_confirm", "awaiting_t3": "t3_biological",
        "awaiting_t4": "t4_candidates", "awaiting_panel": "cell_panel",
        "regression_confirm": "regression_confirm", "transfer_check": "transfer_check"}

#: The packets that check gates already placed: an image with only these out
#: is `checking`, not `gating` (`Engine.dataset_progress`).
CHECKING_KINDS = frozenset(("t1_strip", "transfer_check", "regression_confirm"))

#: [cal] the engine's own cut-points (defined with the vocabulary, so the
#: answer models can describe them without importing the engine).
ENGINE = schemas.ENGINE

#: The provenance method of a gate written for a unit closed for review: the
#: best gate the evidence reached, tagged so the sidebar and reports say a
#: person should check it.
REVIEW_METHOD = "needs_review"

#: The terminal states that judge the marker itself: empty, failed, or for a
#: person to check. Code never reaches one on numbers alone -- a look stands
#: behind it (`close`) -- unless the close says why none could
#: (`unlooked`: the user changed the gate, the data could not be read, the
#: question is the user's). lsp35766_p193 CD8a (2026-10-18) was closed for
#: review by the lineage numbers before any look, at its scored start.
JUDGED_STATES = ("manual_review_recommended", "no_positive_population", "technically_failed",
                 "insufficient_information", "not_binary")

#: The provenance method an empty gate is written with, per terminal state.
EMPTY_GATE_METHOD = {"technically_failed": "failed_marker",
                     "no_positive_population": "no_positive_population"}

SOFT_CAPPING = ("estimators_disagree", "unstable_fit", "size_correlated", "nuclear_bleed",
                "edge_enriched", "illumination_gradient_cells", "log_ambiguous", "pileup",
                # what the contrast check saw (`SessionOptions.observations`)
                "bright_artifacts", "observed_off_pattern")

#: The packets that carry what the contrast check saw of their marker
#: (`Engine.observed_brief`, with `observations: use`).
OBSERVED_PACKETS = ("t2_confirm", "t3_biological", "t4_candidates", "qc_confirm",
                    "regression_confirm")

#: The regression failures a purity push answers (`Engine.purity_push`):
#: the partners check, with the spatial checks an over-low gate drags along.
PURITY_PUSHABLE = frozenset(("partners", "edge_ratio", "spatial_tiles"))

#: The regression checks that say where positives are, not how many: when
#: only these fail, the whole-image look may hold or reject the gate, never
#: move it (`regression_confirm`).
SPATIAL_CHECKS = frozenset(("edge_ratio", "spatial_tiles"))

#: [cal] A population is contaminated (`Engine.lineage_purity`) when this
#: share of its brightest positives sits on an exclusive partner, and that
#: share is this many times the partner's share of all cells. On the PCA
#: benchmark the two markers the user called absent sat at 0.63 and 0.74
#: (8-10 times); every other immune marker at 0.20 or less (1.2 times).
#: `min_top`: the brightest cells a share is read off -- fewer than the
#: purity push calibrates on (`bivariate.THRESHOLDS["control_min_cells"]`): a
#: share near 0.6 is clear on a few dozen cells, and an absent marker has few
#: positives.
LINEAGE = {"contaminated_top": 0.5, "contaminated_vs_prevalence": 3.0, "min_top": 30}


def store() -> SessionStore:
    return SessionStore(KIND)


class engine_for(EngineContext):
    """`with engine_for(call, session_id) as engine:` -- the session locked,
    loaded fresh, and saved when the block succeeds. Every mutation of a
    session goes through this, so the bulk job and the agent's answers never
    overwrite each other."""

    def default_store(self):
        return store()

    def make(self):
        return Engine(self.call, self.session_id, st=self.st)


def unit_key(project, marker):
    return f"{project}::{marker}"


#: [cal] The most readers that answer a session at once unless it says
#: (`SessionOptions.lanes`); below it, as many as the panel's dependencies
#: keep busy (`Engine.useful_lanes`). Measured on the zero-model bench with
#: each answer held back a model call's seconds (tools/bench_gates/perf_bench.py)
#: and live through MCP on lsp11385 (2 lanes: -35 % time, gates as close to the
#: user's; docs/internal/bench/AUTOGATE_PERF_2026-10-29.md). A panel of fewer
#: than `LANES_MIN_UNITS` markers is answered one packet at a time.
LANES = 4
LANES_MIN_UNITS = 4


def lanes_for(record) -> int:
    """The lanes a session runs: what it was started with, else as many as
    its panel keeps busy (`useful_lanes`, stored when it is planned), at most
    `LANES`, for a panel of `LANES_MIN_UNITS` markers or more."""
    chosen = (record.get("options") or {}).get("lanes")
    if chosen:
        return int(chosen)
    if len(record.get("units") or {}) < LANES_MIN_UNITS:
        return 1
    return max(1, min(LANES, int(record.get("useful_lanes") or LANES)))


def passed_by(unit) -> bool:
    """Whether the serial order goes on past `unit` to the markers after it:
    terminal, held on a limit question, accepted at T1 and waiting for its
    audit strip, or a parent set aside for its children (`deferred`)."""
    return unit["state"] in TERMINAL or bool(unit.get("limit_request")) \
        or unit["state"] == "accepted_t1" or unit.get("deferred") == "waiting"


# -- small helpers ---------------------------------------------------------------


def _data(call, project):
    return call.session.data(project)


def _tool(capability):
    """The tool name an agent calls for a capability (hints never restate it)."""
    from plexora.agent import registry

    return registry.tool_name_of(capability)


def _now():
    from plexora.agent.audit import now_iso

    return now_iso()


def _metrics(profile):
    fit = profile.get("fit") or {}
    sep = fit.get("separation") or {}
    return {"d": sep.get("ashman_d"), "valley": sep.get("valley_ratio"),
            "overlap": sep.get("overlap_mass"),
            "disagree": (fit.get("estimators") or {}).get("disagree_share"),
            "pf_spread": (fit.get("boot") or {}).get("pf_spread"),
            "mu_bg": (fit.get("background") or {}).get("mean"),
            "sd_bg": (fit.get("background") or {}).get("sd"),
            "mu_pos": (fit.get("positive") or {}).get("mean"),
            "sd_pos": (fit.get("positive") or {}).get("sd"),
            "fraction": profile.get("positive_fraction"),
            "s2b": fit.get("signal_to_background")}


def compact_profile(profile):
    """What a packet says about a marker's distribution: ~600 characters."""
    fit = profile.get("fit") or {}
    est = fit.get("estimators") or {}
    col_space = profile.get("fit_space")
    m = _metrics(profile)
    to_raw = (lambda v: float(np.expm1(v))) if col_space == "log1p" else (lambda v: v)
    return tableops.jsonable({
        "class": profile.get("distribution_class"),
        "t1_score": (profile.get("t1") or {}).get("score"),
        "t1_reasons": (profile.get("t1") or {}).get("reasons"),
        "separation_d": m["d"], "valley": m["valley"], "overlap": m["overlap"],
        "estimators_raw": {k: to_raw(v) for k, v in est.items()
                           if k in ("gmm3", "gmm2", "kde", "otsu", "bg_outlier")
                           and v is not None},
        "estimators_disagree_share": m["disagree"],
        "gmm_gate": fit.get("gate_raw"), "positive_fraction": m["fraction"],
        "n_positive": profile.get("n_positive"),
        "n_cells": (profile.get("counts") or {}).get("n_finite"),
        "signal_to_background": m["s2b"], "flags": profile.get("flags"),
        "quantiles_raw": dict(zip([f"p{p:g}" for p in profmod.QGRID],
                                  (profile.get("quantiles") or {}).get("raw") or [])),
        "fit_space": col_space,
    })


def confidence_for(unit) -> str:
    """The confidence rule table (plan E.6), from what the unit recorded."""
    e = ENGINE
    path = unit.get("path")
    m = unit.get("metrics") or {}
    c_ai = unit.get("ai_confidence")
    artifacts = len(set(unit.get("artifact_flags") or []))
    soft = [f for f in unit.get("flags") or [] if f in SOFT_CAPPING]
    if image_led_waiver(unit):
        # A membrane (or cytoplasmic, extracellular) stain is under-represented
        # by a nucleus-based cell mean, so the distribution's shape says less
        # about it than a confident look the whole-image check agreed with.
        waived = sorted(set(soft) & set(schemas.IMAGE_LED_RELAXED))
        soft = [f for f in soft if f not in schemas.IMAGE_LED_RELAXED]
        if waived:
            unit["confidence_notes"] = [
                f"{', '.join(waived)} did not cap confidence: a "
                f"{(unit.get('context') or {}).get('compartment')} stain is judged from the "
                "image, and the look and the whole-image check agreed"]
    # T4's distance from the GMM gate, in the steps its candidates took; a
    # gate at a partner's negative control stands on that control, not on
    # the distance (`ctrl:` steps).
    step_sd = unit.get("delta_step_sd")
    delta = abs(step_sd if step_sd is not None else (unit.get("delta_bg_sd") or 0.0))
    if str(unit.get("chosen_step") or "").startswith("ctrl:"):
        delta = 0.0
    d = m.get("d") or 0.0
    if path == "t1":
        level = "high" if unit.get("audited") else "moderate"
    elif path == "transfer":
        level = unit.get("transfer_confidence") or "moderate"
    elif path in ("t2", "t3"):
        if (c_ai or 0) >= e["high_ai"] and d >= profmod.THRESHOLDS["weak_d"] and not artifacts:
            level = "high"
        elif (c_ai or 0) >= e["moderate_ai"] and d >= profmod.THRESHOLDS["weak_d"] \
                and not artifacts and biology_agrees(unit):
            # Intensity, a reliable partner, the image and the expected
            # biology all agree: more than a confident look alone.
            level = "high"
        elif (c_ai or 0) >= e["moderate_ai"]:
            # How many technical remarks a look wrote is not how good the gate
            # is: any remark caps the gate at moderate (below), never lower --
            # a low gate is no reference, and its dependants would lean on a
            # weaker partner instead.
            level = "moderate"
        else:
            level = "low"
    elif path == "t4":
        if delta <= e["delta_high"] and (c_ai or 0) >= e["high_ai"] and not artifacts:
            level = "high"
        elif delta <= e["delta_moderate"] and (c_ai or 0) >= e["moderate_ai"] \
                and d >= profmod.THRESHOLDS["weak_d"]:
            level = "moderate"
        else:
            level = "low"
    elif path == "panel":
        from plexora.plugins.gating.server.autogate import hypotheses

        level = hypotheses.confidence(unit)
    elif path == "budget":
        level = "low"
    else:
        level = "low"
    order = ("low", "moderate", "high")
    cap = "high"
    if soft or unit.get("regression_confirmed") or artifacts >= 1:
        cap = "moderate"
    if cell_exclusions.heavy(unit.get("qc_exclusion")):
        # Most of the image failed QC: what remains may not be representative.
        # A cap, never a route -- the evidence is judged as usual.
        cap = "moderate" if cap == "high" else cap
    if "pattern_mismatch" in (unit.get("look_flags") or ()) or unit.get("t4_stopped_mixed"):
        # The stain was not the compartment's pattern, or the gate stopped at
        # a row that held both kinds of cell: a doubt, never a route.
        cap = "moderate" if cap == "high" else cap
    if unit.get("lineage_seen_real"):
        # The brightest positives sit on an exclusive lineage by the numbers,
        # and the whole image says the stain is real: the population stands,
        # the doubt about where its edge is does too.
        cap = "moderate" if cap == "high" else cap
    failed = (unit.get("regression") or {}).get("failed") or []
    if failed and not unit.get("regression_confirmed"):
        cap = "low"
    if (unit.get("context") or {}).get("source") == "ai" or unit.get("condition"):
        # A conditional gate ("positive only within CD45+") is written as the
        # plain gate at its threshold: it stands on the partner's gate too.
        cap = "moderate" if cap == "high" else cap
    from plexora.plugins.gating.server.autogate import stain_link

    stain_cap = stain_link.cap(unit)
    if stain_cap is not None and order.index(cap) > order.index(stain_cap):
        # QC's stain check flagged the stain (weak; failed, or called failed
        # by one reader): the gate stands on gating's own evidence, below the
        # confidence a stain nobody doubted would get, and is listed.
        cap = stain_cap
    if order.index(level) > order.index(cap):
        level = cap
    return level


def biology_agrees(unit) -> bool:
    """Every line of evidence agrees: the look saw the stain pattern the
    marker's compartment has, and the start was placed by a partner curve on
    a reliable gate."""
    compartment = (unit.get("context") or {}).get("compartment")
    fits = (schemas.COMPARTMENT_POLICY.get(compartment) or {}).get("patterns") or ()
    if (unit.get("look") or {}).get("pattern") not in fits:
        return False
    scored = unit.get("scoring") or {}
    if scored.get("basis") != "coexpression":
        return False
    lead = scored.get("leading")
    return any(p.get("marker") == lead and p.get("gate_confidence") in ("high", "moderate")
               for p in scored.get("partners") or [])


def image_led_waiver(unit) -> bool:
    """Whether an image-led compartment's shape flags stop capping confidence
    (`schemas.COMPARTMENT_POLICY`). The image has to say so twice: a confident
    look confirmed by a second one (beside a reference, or the candidates)
    with the numeric checks passing, or a whole-image check confirmed by eye.
    One first look alone never lifts the cap -- that would let an agent that
    answers "about right" to everything buy high confidence."""
    compartment = (unit.get("context") or {}).get("compartment")
    policy = schemas.COMPARTMENT_POLICY.get(compartment) or {}
    if not policy.get("image_led") or unit.get("path") not in ("t2", "t3", "t4"):
        return False
    if (unit.get("ai_confidence") or 0) < ENGINE["t2_min_confidence"]:
        return False
    if unit.get("regression_confirmed"):
        return True
    regression = unit.get("regression") or {}
    return unit.get("path") in ("t3", "t4") and bool(regression.get("ok"))


def state_for(confidence) -> str:
    return "accepted" if confidence in ("high", "moderate") else "accepted_low_confidence"


def start_low(unit):
    """The gate the unit's looks started from: the scored proposal, or the
    Auto gate. Distances (regression, T4 confidence) are measured from it."""
    start = unit.get("start") or {}
    return start.get("low") if start.get("low") is not None else unit.get("gmm")


def compact_scoring(result, partners) -> dict:
    """What a unit keeps of `scoring.score` (and a packet shows): the
    proposal, its basis, and each candidate with its scores, rounded."""
    def r(value):
        return None if value is None else float(f"{float(value):.4g}")

    candidates = []
    for cand in result.get("candidates") or []:
        entry = {"id": cand["id"], "family": cand["family"], "low": r(cand["low"]),
                 "fraction": r(cand.get("fraction")), "score": r(cand.get("score")),
                 "components": {k: r(v) for k, v in (cand.get("components") or {}).items()}}
        for key in ("robust", "relation", "elasticity", "rise"):
            if cand.get(key) is not None:
                entry[key] = r(cand[key]) if isinstance(cand[key], float) else cand[key]
        candidates.append(entry)
    background = result.get("background") or {}
    return {"version": result.get("version"), "proposal": r(result.get("proposal")),
            "basis": result.get("proposal_source"), "leading": result.get("leading"),
            "background": {k: v if isinstance(v, str) else r(v) for k, v in background.items()},
            "region": result.get("region"), "notes": list(result.get("notes") or []),
            "control": None if not result.get("control") else {
                "value": r(result["control"]["value"]), "by": result["control"]["by"],
                "n": result["control"]["n"]},
            "partners": [{k: p[k] for k in ("marker", "relation", "direction",
                                            "gate_confidence", "weight", "derived",
                                            "down_weighted") if p.get(k) is not None}
                         for p in partners],
            "candidates": candidates}


# -- the engine -------------------------------------------------------------------


def judged_limits(unit, col):
    """(lo, hi) in the fit space: the gate may not cross an interval a look
    at candidates judged -- one judged `own_stain` keeps the gate below it,
    one judged `unstained` / `neighbour_only` above it. Only intervals on the
    side the unit's candidate left them on count (`Engine.clamp_to_judged`)."""
    g = float(col.to_fit(unit["candidate"]))
    lo, hi = -np.inf, np.inf
    for a, b, word in unit.get("judged") or ():
        fa, fb = float(col.to_fit(a)), float(col.to_fit(b))
        if word == "own_stain" and fa >= g - 1e-9:
            hi = min(hi, fa)
        elif word in ("unstained", "neighbour_only") and fb <= g + 1e-9:
            lo = max(lo, fb)
    return lo, hi


class Engine(BaseEngine):
    """One session, loaded; mutate through methods, then `save()`."""

    TERMINAL = TERMINAL
    ASKS = ASKS
    BUDGETED_KINDS = BUDGETED_KINDS
    SETUP_KINDS = schemas.SETUP_KINDS
    #: Out alone: a set-up answer changes what every packet says, and an audit
    #: strip settles several markers at once.
    EXCLUSIVE_KINDS = schemas.SETUP_KINDS + schemas.PLAN_KINDS + ("t1_strip",)
    INVALID_ANSWERS = ENGINE["invalid_answers"]
    ANSWER_CAPABILITY = "gating.answer"
    NEXT_CAPABILITY = "gating.next"
    UNIT_NOUN = "marker"
    MODULE = "gating"

    def __init__(self, call, session_id, *, st=None):
        super().__init__(call, session_id, st=st or store())
        #: The packet a rerender is drawing again, so the partners its look
        #: draws are recorded against it (`note_partners_drawn`).
        self._rerendering = None

    def charges(self, kind, units) -> bool:
        """A cell panel read again (`hypotheses.read_due` > 1: the second or
        third reader of a contested look, VERSION 9) is the look already
        paid for, shown to a reader that never saw it: the session counts
        it, the marker's allowance does not, and it goes out at the limit --
        the look is not read until it has. Its number is the controller's
        to bound (two more reads a look at most, `looks_max` looks). Counted
        as looks, three contested looks spent the six of the default
        allowance, and LSP35766A (2026-12-01) asked the user to continue for
        six markers -- PDPN after one look read three times, one twice and
        one once."""
        from plexora.plugins.gating.server.autogate import hypotheses

        if kind == "cell_panel" and any(hypotheses.read_due(u) > 1 for u in units or ()):
            return False
        return super().charges(kind, units)

    #: Whether a context sheet drawn now may leave out rows the reader was
    #: already shown (`packets._sheet`, `sheets: trim`). The briefing those
    #: rows are read from is the default reader's (`packets.briefed`), so only
    #: a packet for that reader, one at a time, is trimmed -- the packets
    #: `next_packet` sends as a delta; a lane's go whole.
    sheet_trim = True

    def issue(self, unit=None, *, reader=None, parallel=None, tasks=None):
        from plexora.agent.sessions.engine import DEFAULT_READER

        self.sheet_trim = ((reader or DEFAULT_READER) == DEFAULT_READER
                           and not (parallel and int(parallel) > 1))
        try:
            return super().issue(unit, reader=reader, parallel=parallel, tasks=tasks)
        finally:
            self.sheet_trim = True

    def rerender(self, packet_id):
        from plexora.agent.sessions.engine import DEFAULT_READER

        self._rerendering = packet_id
        entry = self.record["outstanding"].get(packet_id) or {}
        self.sheet_trim = (entry.get("reader") or DEFAULT_READER) == DEFAULT_READER
        try:
            return super().rerender(packet_id)
        finally:
            self._rerendering = None
            self.sheet_trim = True

    def _migrate(self):
        """A session stored while gating had its per-cell model (removed
        2026-10-12) resumes without it: a unit waiting on the model's
        correction goes back to its regression, a correction packet still
        out is dropped, and the old `hybrid` option's tiles become `tiles`.
        Whatever else the model left on the record (`cellcall`,
        `model_withheld`, a unit's `model`) is never read."""
        super()._migrate()
        record = self.record
        options = record["options"]
        if "classifier" not in record:
            # Stored before the classifier layer (2026-10-19): it resumes
            # without one, as it was started.
            record["classifier"] = {"schema": 0}
            options["classifier"] = "off"
        # Stored under an engine's first name (classic, candidates): it keeps
        # that engine (one stored before the option is v1, `option_defaults`).
        options["engine"] = schemas.engine_name(options["engine"])
        if "hybrid" in options:
            if options.pop("hybrid") in ("tiles", "full"):
                options["tiles"] = True
        for unit in (record.get("units") or {}).values():
            if unit.get("state") == "awaiting_correction":
                unit["state"] = "awaiting_regression"
        held = record["outstanding"]
        dropped = [pid for pid, entry in held.items() if entry.get("kind") == "correction_check"]
        for packet_id in dropped:
            del held[packet_id]
        if dropped:
            self._sync_outstanding()

    # -- the workflow's hooks (`BaseEngine`) --

    def option_defaults(self):
        """What a stored session's missing options are completed with: today's
        defaults, except the engine -- a session stored before the engine
        option (2026-10-20) ran v1, whatever the default is now -- and the
        contrast check that goes with it."""
        from plexora.plugins.gating.capabilities_session import option_defaults

        return {**option_defaults(), "engine": "v1",
                "display_check": schemas.DISPLAY_CHECK_DEFAULT["v1"],
                "basic_qc": schemas.BASIC_QC_DEFAULT["v1"],
                # A session stored before QC's stain check was evidence here
                # (2026-11-23) goes on as it started: no stain reads.
                "stain_check": "off"}

    def unit_key_of(self, ref):
        # A v4 group's look drawn from another image than the deciding unit's
        # names that image (`project`) and the unit it informs (`unit`).
        return ref.get("unit") or unit_key(ref["project"], ref["marker"])

    # -- the multi-view looks (`SessionOptions.tiles`) --

    def tiles_on(self) -> bool:
        """Whether the session draws its looks as the 2 x 2 multi-view block
        (`SessionOptions.tiles`)."""
        return bool(self.options["tiles"])

    def split_on(self, unit, look) -> bool:
        """Whether a look draws its cells as DNA | marker | combined
        (`SessionOptions.split_views`): under `bright_rechecks`, a look at
        candidates (`t4`) of a marker that is not dim -- no `weak_signal`,
        class not `continuous` / `long_tail`. Split on every dim marker's look
        and recheck (2026-10-20 A/B) the dim ones lost (pooled |gap| 0.537 ->
        0.669; p193 CD8a and SOX9 by more than 0.3): the gate sits near their
        background, which then draws grey everywhere and reads as haze. The
        rechecks of the other markers gained (0.248 -> 0.168); this option
        is that finding, still to be confirmed on images it was not found on."""
        if self.options["split_views"] != "bright_rechecks" or look != "t4":
            return False
        return not ("weak_signal" in (unit.get("flags") or ())
                    or unit.get("class") in ("continuous", "long_tail"))

    def split_row(self, unit, a, b):
        """The points a mixed row from `a` to `b` is split into
        (`lattice.split`), joined to the unit's frozen lattice; [] when the
        row is no wider than `lattice.SPLIT_MIN_SD` background sds."""
        from plexora.plugins.gating.server.autogate import lattice as latmod

        sd = (((unit.get("scoring") or {}).get("background") or {}).get("sd_fit")
              or (unit.get("metrics") or {}).get("sd_bg"))
        if not sd:
            return []
        ds = _data(self.call, unit["project"])
        return latmod.split(self.lattice_for(unit), ds, unit["marker"], a, b, core_sd=float(sd),
                            high=unit.get("high"))

    # -- what the contrast check saw (`SessionOptions.observations`) --

    def observations_on(self) -> bool:
        """Whether gating uses what the contrast check saw of each marker
        (`SessionOptions.observations`)."""
        return self.options["observations"] == "use"

    # -- the looks place the gate (`SessionOptions.vision_first`) --

    def vision_first_on(self) -> bool:
        """Whether looks, not the distribution, place a weak marker's gate
        (`SessionOptions.vision_first`)."""
        return bool(self.options["vision_first"])

    def weak_distribution(self, unit) -> bool:
        """Whether the unit's distribution says little about where its gate
        goes: a weak class, estimators that disagree, or an Auto gate that
        calls nearly every cell positive."""
        flags = set(unit.get("flags") or ())
        fraction = ((unit.get("summary") or {}).get("positive_fraction") or 0.0)
        return (unit.get("class") in schemas.WEAK_CLASSES or "estimators_disagree" in flags
                or fraction > 0.9)

    def vision_start(self, unit, ds):
        """With vision first, on a weak distribution: the first look starts at
        the lowest dim cell the contrast check saw stained (`obs:dim`), else
        at the `VISION_START_SHARE` rung -- not at the noise ceiling, where
        no dim positive is ever shown to a look. A start already below the
        dim cells stays. Never across a judged row."""
        from plexora.plugins.gating.server.autogate import lattice as latmod

        if not self.vision_first_on() or not self.weak_distribution(unit):
            return
        start = unit.get("start") or {}
        anchor = next((float(c["low"]) for c in (unit.get("scoring") or {}).get("candidates") or ()
                       if c.get("id") == "obs:dim" and c.get("low") is not None), None)
        if anchor is not None:
            # A dim cell seen stained is a positive: the gate goes no higher.
            target, basis = anchor, "vision:obs"
            if start.get("low") is not None and float(start["low"]) <= anchor:
                return
        else:
            found = latmod.rungs(profmod.column(ds, unit["marker"]),
                                 (schemas.VISION_START_SHARE,))
            if not found:
                return
            target, basis = found[0][1], f"vision:rung:{schemas.VISION_START_SHARE * 100:g}"
        if unit.get("judged") or unit.get("judged_rows"):
            target = self.clamp_to_judged(unit, ds, target, why="vision")
        before = start.get("low")
        unit["start"] = {**start, "source": "scoring", "low": float(target), "basis": basis,
                         "vision": True, "before": before}
        unit["candidate"] = float(target)
        unit["source"] = "scoring"
        unit.pop("lattice", None)
        self.log(event="vision_start", unit=unit_key(unit["project"], unit["marker"]),
                 before=before, start=float(target), basis=basis)

    def _calibration_of(self, project):
        cache = self.__dict__.setdefault("_calibrations", {})
        if project not in cache:
            from plexora.agent.evidence import calibration

            try:
                cache[project] = calibration.load_current(self.call.session, project)
            except Exception:
                cache[project] = None
        return cache[project]

    def forget_observed(self, project):
        """Drop this call's copy of `project`'s calibration (a contrast
        check's answer just stored what it saw)."""
        self.__dict__.get("_calibrations", {}).pop(project, None)

    def observed_for(self, unit):
        """What the contrast check saw of the unit's marker, read for gating,
        or None when no check said anything about it:

        {channel, pattern_seen, stain_location, n_dim, dim_stained: [cells],
         dim_anchor, n_bright, artifacts: [cells], bright_artifacts,
         off_pattern}

        `dim_anchor` is the lowest table value among the dim cells seen
        stained, when at least `OBSERVED_MIN["dim_stained"]` were and they
        were read on the gate's own column; `bright_artifacts` is true when
        at least `OBSERVED_MIN["bright_artifact"]` of the brightest were
        debris; `off_pattern` when the stain was not a kind the marker's
        compartment has (`schemas.OBSERVED_FITS`), or lay between the cells
        of a marker that is not extracellular."""
        from plexora.agent.evidence import calibration
        from plexora.plugins.gating.server.autogate import views

        if unit is None:
            return None
        record = self._calibration_of(unit["project"])
        if not record:
            return None
        try:
            channel = views.image_channel(_data(self.call, unit["project"]), unit["marker"])
        except Exception:
            return None
        seen = calibration.observed(record, channel) if channel else None
        if not seen:
            return None
        entry = (record.get("channels") or {}).get(channel) or {}
        column = (entry.get("anchors") or {}).get("column")
        dim = list(seen.get("dim") or [])
        bright = list(seen.get("bright") or [])
        stained = [d for d in dim if d.get("stained")]
        debris = [b for b in bright if b.get("artifact")]
        least = dict(schemas.OBSERVED_MIN)
        if self.vision_first_on():
            # One dim cell seen stained is what the image says; the looks judge it.
            least["dim_stained"] = 1
        anchor = None
        if len(stained) >= least["dim_stained"] and column in (None, unit["marker"]):
            anchor = float(min(float(d["value"]) for d in stained))
        compartment = (unit.get("context") or {}).get("compartment")
        fits = schemas.OBSERVED_FITS.get(compartment)
        kind = schemas.OBSERVED_KINDS.get(seen.get("pattern_seen"))
        off = fits is not None and (
            (kind is not None and kind not in fits)
            or (seen.get("stain_location") == "between_cells" and compartment != "extracellular"))
        return {"channel": channel, "pattern_seen": seen.get("pattern_seen"),
                "stain_location": seen.get("stain_location"),
                "n_dim": len(dim), "dim_stained": stained, "dim_anchor": anchor,
                "n_bright": len(bright), "artifacts": debris,
                "bright_artifacts": len(debris) >= least["bright_artifact"],
                "off_pattern": bool(off)}

    def observed_findings(self, unit, low=None) -> list:
        """The findings of `observed_for` that bear on a gate at `low` (the
        unit's candidate by default): `dim_below` (dim cells seen stained sit
        under it), `bright_artifacts`, `off_pattern`. [] with observations
        off or nothing seen."""
        if not self.observations_on():
            return []
        seen = self.observed_for(unit)
        if not seen:
            return []
        low = unit.get("candidate") if low is None else low
        out = []
        if seen["dim_anchor"] is not None and low is not None and seen["dim_anchor"] < float(low):
            out.append("dim_below")
        if seen["bright_artifacts"]:
            out.append("bright_artifacts")
        if seen["off_pattern"]:
            out.append("off_pattern")
        return out

    def note_observed(self, unit):
        """Record on the unit what the contrast check saw (`unit.observed`,
        for packets and the report) and the soft flags it raises; returns
        the findings for the unit's current candidate. [] with observations
        off or nothing seen."""
        findings = self.observed_findings(unit)
        seen = self.observed_for(unit) if self.observations_on() else None
        if not seen:
            return findings
        flags = list(unit.get("flags") or [])
        if seen["bright_artifacts"] and "bright_artifacts" not in flags:
            flags.append("bright_artifacts")
        if seen["off_pattern"] and "observed_off_pattern" not in flags:
            flags.append("observed_off_pattern")
        unit["flags"] = flags
        unit["observed"] = {"line": observed_line(seen), "findings": findings,
                            "dim_anchor": seen["dim_anchor"]}
        return findings

    def observed_brief(self, packet):
        """`evidence.observed`: what the contrast check saw of this packet's
        marker, in a few words, and the guide entry that says how to weigh
        it (with observations on)."""
        if not self.observations_on() or packet.get("kind") not in OBSERVED_PACKETS:
            return
        evidence = packet.get("evidence")
        refs = packet.get("units") or []
        if not isinstance(evidence, dict) or len(refs) != 1:
            return
        unit = self.record["units"].get(unit_key(refs[0]["project"], refs[0]["marker"]))
        seen = self.observed_for(unit)
        if not seen:
            return
        brief = {"pattern_seen": seen["pattern_seen"], "stain_location": seen["stain_location"]}
        if seen["n_dim"]:
            values = [float(d["value"]) for d in seen["dim_stained"]]
            brief["dim"] = (f"{len(values)} of {seen['n_dim']} dim cells stained"
                            + (f" (values {min(values):.4g}-{max(values):.4g})" if values else ""))
        if seen["n_bright"]:
            brief["bright"] = (f"{len(seen['artifacts'])} of {seen['n_bright']} of the brightest "
                               "look like artifacts")
        evidence["observed"] = {k: v for k, v in brief.items() if v is not None}
        if isinstance(evidence.get("guide"), list) and "observed" not in evidence["guide"]:
            evidence["guide"].append("observed")
        elif "how_to_read" in evidence and self.options["reading"] == "every_packet":
            from plexora.plugins.gating.server.autogate import packets

            evidence["how_to_read"] += "; " + packets.READING_GUIDE["observed"]

    def observed_digest(self, project) -> str:
        """A short hash of what the contrast check saw on `project` (every
        marker's), for the memo key with observations on."""
        import hashlib
        import json

        from plexora.agent.evidence import calibration

        record = self._calibration_of(project) or {}
        seen = {name: calibration.observed(record, name)
                for name in sorted((record.get("choices") or {}))}
        blob = json.dumps(seen, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:12]

    def partner_panels(self, unit):
        """{co, anti, gates, markers} for a multi-view look (`collage`'s `co` /
        `anti` panels): one expected and one not-expected partner of the
        marker (`partners.partner_plan`: gated partners first), by image channel, with the gates this run holds for
        them; {} when the marker has none. A `subset_any` group is one
        expected panel: its channels as a list, drawn together."""
        from plexora.plugins.gating.server.autogate import context, partners, views

        ds = _data(self.call, unit["project"])
        panel = self.panel_for(unit["project"])
        entries = panel.get("entries") or {}
        channels = {m: views.image_channel(ds, m) for m in ds.table.markers}
        present = {m for m, c in channels.items() if c and m != unit["marker"]}
        book = self.ledger(unit["project"], without=unit)
        gated = {m: e["gate"] for m, e in book.items()
                 if e["grade"] not in ("failed", "pending") and e.get("gate") is not None}
        plan = partners.partner_plan(entries, unit["marker"], present, {}, 1, set(gated),
                                     dropped=context.dropped_pairs(panel))
        out = {"markers": {}, "gates": {}}
        for p in plan:
            if p["kind"] in out["markers"]:
                continue
            members = p.get("members") or [p["marker"]]
            out["markers"][p["kind"]] = p["marker"]
            out[p["kind"]] = [channels[m] for m in members] if p.get("members") \
                else channels[p["marker"]]
            # Read by the record of what a look drew (`note_partners_drawn`),
            # not by `collage`.
            out.setdefault("relations", {})[p["kind"]] = p["relation"]
            if p.get("members"):
                out.setdefault("members", {})[p["kind"]] = list(members)
            for m in members:
                if m in gated:
                    out["gates"][channels[m]] = float(gated[m])
        return out if out["markers"] else {}

    def compartment_record(self, project):
        """The image's compartment check (`qc.cells.compartment`): QC's, when
        the active QC result has one of this version, else measured here
        once -- from full-resolution pixels, on the cells QC leaves in
        (`cells.values` hides the rest) -- and kept with the session so a
        replay reads the same."""
        from plexora.plugins.qc.server.cells import compartment

        held = self.record.setdefault("compartment", {})
        if project in held:
            return held[project]
        found = None
        try:
            from plexora.plugins.qc.server import results as qc_results

            active = qc_results.active(qc_results.load(project)) or {}
            stored = (active.get("cells") or {}).get("compartment")
            if stored and stored.get("version") == compartment.VERSION \
                    and stored.get("status") != "skipped":
                found = {**stored, "source": "qc"}
        except Exception:  # noqa: BLE001 -- measured here instead
            found = None
        if found is None:
            from plexora.plugins.gating.server.autogate import cells as cellmod

            ds = self.call.session.data(project)

            def values_of(marker):
                try:
                    return cellmod.values(ds, marker)
                except Exception:  # noqa: BLE001
                    return None

            found = {**compartment.for_dataset(self.call.session, ds, values_of),
                     "source": "gating"}
        held[project] = found
        self.log(event="compartment_check", project=project, status=found.get("status"),
                 flags=sorted((found.get("flags") or {}).keys()), source=found.get("source"),
                 why=found.get("why"))
        return found

    def segmentation_note(self, project):
        """{note, signals} when this image's cell outlines are approximate --
        another platform's segmentation carried onto it, or its looks keep
        naming `segmentation` (`segmentation.note`) -- else None. What the
        record and table say is read once per session and image."""
        from plexora.plugins.gating.server.autogate import segmentation

        held = self.record.setdefault("segmentation_signals", {})
        if project not in held:
            try:
                held[project] = segmentation.static_signals(_data(self.call, project))
            except Exception:  # a note is a guide; a look never fails on it
                held[project] = []
        signals = list(held[project])
        looks = segmentation.look_signal(self.units_of(project))
        if looks:
            signals.append(looks)
        return segmentation.note(signals)

    def note_partners_drawn(self, unit, *, kind=None, tiles=None, plot=None):
        """Record on the unit which partners the look being built draws
        (`unit["partners_drawn"]`, one entry a look: {look, kind, tiles,
        plot}), so a gate's review names the partners its looks showed and
        not every partner the vocabulary knows (`explain.build`). The look
        is the packet's ordinal (its id is given after the builder returns:
        `unit["packets"][look - 1]`); a rerender of the same look replaces
        its entry, and a second call while one look is built (the sheet's
        plot after the collage's tiles) fills it in. An entry past the
        unit's last packet is a look that was never sent; readers skip it."""
        packets = unit.get("packets") or []
        again = getattr(self, "_rerendering", None)
        look = packets.index(again) + 1 if again in packets else len(packets) + 1
        drawn = unit.setdefault("partners_drawn", [])
        entry = next((e for e in drawn if e.get("look") == look), None)
        if entry is None:
            entry = {"look": look, "kind": kind, "tiles": [], "plot": None}
            drawn.append(entry)
        if kind is not None:
            entry["kind"] = kind
        if tiles is not None:
            entry["tiles"] = list(tiles)
        if plot is not None:
            entry["plot"] = dict(plot)
        return entry

    def unit_ref(self, unit):
        return {"project": unit["project"], "marker": unit["marker"]}

    def unit_label(self, unit):
        return unit["marker"]

    def ref_label(self, ref):
        return ref["marker"]

    def builders(self):
        from plexora.plugins.gating.server.autogate import packets

        return packets.BUILDERS

    def transitions(self):
        from plexora.plugins.gating.server.autogate import transitions

        return transitions.APPLY

    def answer_type(self):
        return answer_models.Answer

    def schema_for(self, kind):
        return answer_models.schema_for(kind)

    def memo_key(self, packet, images):
        # A QC change changes which cells the numbers and pictures describe:
        # an answer given before it is not replayed after it.
        qc = (packet.get("evidence") or {}).get("qc_exclusion") or {}
        extra = (f"qc:{qc.get('mode')}:{qc.get('fingerprint')}",) if qc.get("applied") else ()
        if self.tiles_on():
            # The multi-view looks are other pictures: off, the key is today's.
            extra += ("tiles:1",)
        if self.vision_first_on():
            # Other starts and other candidates: off, the key is today's.
            extra += ("vision_first:1",)
        check = str((packet.get("evidence") or {}).get("check") or "")
        if check.startswith("reader_"):
            # A look read again is the same picture: its readings are kept
            # apart, so a reuse replays each reading, never the first twice.
            extra += (f"read:{check}",)
        project = (packet.get("evidence") or {}).get("project")
        if self.observations_on() and project:
            # What the contrast check saw shapes the start and the fields:
            # off, the key is today's.
            extra += (f"observed:{self.observed_digest(project)}",)
        return memo.key(packet, images, versions=extra)

    def memo_get(self, project, key):
        return memo.get(project, key, self.options["agent"])

    def memo_put(self, project, key, answer, **about):
        memo.put(project, key, self.options["agent"], answer, **about)

    def narrate(self, packet):
        from plexora.plugins.gating.server.autogate import packets

        return packets.narrate(packet)

    def lean(self, packet):
        from plexora.plugins.gating.server.autogate import packets

        look = packet.pop("_look_project", None)
        if look is not None and packet.get("units"):
            # A v4 group's look drawn from another of its images
            # (`hypotheses._pooled_packet`): the packet is about that image,
            # its answer goes to the scale image's unit.
            ref = packet["units"][0]
            packet["units"][0] = {"project": look, "marker": ref["marker"],
                                  "unit": self.unit_key_of(ref)}
            self.record.setdefault("look_images", {})[packet["packet_id"]] = look
        self._qc_brief(packet)
        self.observed_brief(packet)
        return packets.lean(packet, self.options)

    def _qc_brief(self, packet):
        """`evidence.qc_exclusion`: which cells this packet's numbers and
        pictures were drawn from (QC failures left out), in a few fields."""
        evidence = packet.get("evidence")
        if not isinstance(evidence, dict) or not evidence.get("project"):
            return
        try:
            ds = _data(self.call, evidence["project"])
            block = cell_exclusions.describe(ds, marker=evidence.get("marker"))
        except Exception:
            return
        if not block.get("applied"):
            return
        brief = {k: block[k] for k in ("mode", "applied", "n_left_out", "fraction",
                                       "fingerprint", "warning", "n_not_called",
                                       "channel_verdict", "digest") if k in block}
        evidence["qc_exclusion"] = brief

    def limit_request(self, unit, why, granted):
        used = unit.get("used") or budgets.empty()
        return {"marker": unit["marker"], "project": unit["project"], "why": why,
                "words": schemas.LIMIT_WORDS.get(why, why),
                "looks": int(used.get("packets", 0)), "rounds": int(unit.get("rounds", 0)),
                "extension": granted + 1, "max_extensions": int(self.options["max_extensions"]),
                "proposed": unit.get("candidate"), "announced": False}

    def units_of(self, project):
        return [self.record["units"][unit_key(project, m)] for m in self.record["order"]
                if unit_key(project, m) in self.record["units"]]

    def pixel_for(self, project):
        """What one pixel of `project` is worth for this session's pictures:
        the image's own calibration, else the session's value once set up
        (`pixel_setup`; `source: "estimated"`, drawn as approximate), else
        the estimate while the set-up waits, else None."""
        from plexora.server.utils import pixel_scale

        own = pixel_scale.pixel_size(self.call.session.project(project))
        if own:
            return own
        entry = ((self.record.get("pixel") or {}).get("projects") or {}).get(project) or {}
        value = entry.get("value") or (entry.get("estimate") or {}).get("microns_per_pixel")
        if not value:
            return None
        return {"value": float(value), "unit": "µm", "source": "estimated",
                "basis": entry.get("basis") or "estimate"}

    def lattice_for(self, unit):
        """The unit's lattice (`lattice.build`), built the first time a look
        needs it and frozen: every later look -- whatever the answers were --
        chooses among the same points."""
        from plexora.plugins.gating.server.autogate import lattice as latmod

        lat = unit.get("lattice")
        if lat is not None and lat.get("version") == latmod.VERSION:
            return lat
        ds = _data(self.call, unit["project"])
        refs = self.references_ready(unit)
        start = unit.get("start") or {}
        unit["lattice"] = latmod.build(
            ds, unit["marker"], gmm=unit.get("gmm"),
            estimators_raw=(unit.get("summary") or {}).get("estimators_raw"),
            references=refs, high=unit.get("high"), seed=int(self.options["seed"]),
            scoring=unit.get("scoring"),
            start=start.get("low") if start.get("source") == "scoring" else None,
            with_rungs=self.vision_first_on() and self.weak_distribution(unit))
        unit["depends_on"] = {r["marker"]: float(r["gate"]) for r in refs}
        return unit["lattice"]

    def field_um(self):
        return float(self.options["field_um"])

    def check_user_edit(self, unit) -> bool:
        """True (and the unit closed) when the user changed the gate in the
        viewer since the session read or wrote it."""
        if unit["state"] in TERMINAL:
            return False
        ds = _data(self.call, unit["project"])
        gate = model.get_gate(ds, unit["marker"])
        current = [gate["low"], gate["high"]]
        known = [unit.get("seen"), unit.get("written")]
        if any(k is not None and _same_pair(current, k) for k in known):
            return False
        unit["user_edited"] = True
        self.close(unit, "manual_review_recommended",
                   "the gate was changed in the viewer while the session was deciding it; "
                   "the user's gate is kept", unlooked="user_edit")
        return True

    def write(self, unit, low, *, method, confidence, state, tier, empty=False):
        """Store `low` for the unit's marker (apply mode) with a child receipt
        and a provenance row. Returns the receipt's operation id or None.

        `empty=True` writes the empty gate of a failed or all-negative marker:
        low == high at the column's maximum (exact, not snapped), `low` ignored."""
        with self.timed("write"):
            return self._write(unit, low, method=method, confidence=confidence, state=state,
                               tier=tier, empty=empty)

    def _write(self, unit, low, *, method, confidence, state, tier, empty):
        from plexora.agent.receipts import make_receipt
        from plexora.plugins.gating.capabilities import gate_undo_hint
        from plexora.plugins.gating.server.autogate import provenance

        ds = _data(self.call, unit["project"])
        marker = unit["marker"]
        gate = model.get_gate(ds, marker)
        desc = model._description(ds).get(marker) or {}
        # A low at or above the high bound passes no cell: stored as the empty
        # gate there (`model.set_gate(empty=True)`), which counts the same cells.
        no_cell = empty
        if empty:
            top = float(desc.get("max") if desc.get("max") is not None else gate["high"])
            snapped_low = snapped_high = top
            method = EMPTY_GATE_METHOD.get(state, method)
            confidence = confidence or state_confidence(state)
        else:
            high = unit.get("high") if unit.get("high") is not None else gate["high"]
            if float(low) >= float(high):
                # A lattice point above every cell (an up-step or a guard
                # edge past the column's maximum, `lattice.build`).
                snapped_low = snapped_high = float(high)
                no_cell = True
            else:
                snapped_low, snapped_high = model.snap_to_grid(low, high, desc)
                if not snapped_low < snapped_high:
                    snapped_low, snapped_high = float(low), float(high)
        unit["final"] = snapped_low
        unit["confidence"] = confidence
        # Which QC calls the estimate stood on: a QC change afterwards makes
        # this gate stale (`capabilities_autogate.stale_qc`).
        qc_now = cell_exclusions.describe(ds, marker=marker)
        detail = {"qc_exclusion": {"mode": qc_now.get("mode"),
                                   "applied": bool(qc_now.get("applied")),
                                   "fingerprint": qc_now.get("fingerprint"),
                                   "n_left_out": qc_now.get("n_left_out")},
                  "qc_flags": unit.get("flags"), "bio_flags": unit.get("bio_flags"),
                  "artifact_flags": unit.get("artifact_flags"),
                  "references": unit.get("references"), "decisions": unit.get("packets"),
                  "artifacts": unit.get("artifacts"), "regression": unit.get("regression"),
                  "class": unit.get("class"), "t1_score": (unit.get("t1") or {}).get("score"),
                  "reason": unit.get("reason"),
                  "confidence_notes": unit.get("confidence_notes")}
        if unit.get("condition"):
            detail["condition"] = unit["condition"]
        if unit.get("transfer"):
            # Carried from another image of the dataset: from which, through
            # which alignment, and what that image's class was.
            detail["transfer"] = unit["transfer"]
        if unit.get("group"):
            # Engine v4: the group of aligned images the gate was decided in.
            detail["group"] = unit["group"]
        depends = unit.get("depends_on") or {r["marker"]: r["gate"]
                                             for r in unit.get("reference_gates") or []}
        if depends:
            # The partner gates this one stood on: `gating_qc` flags it when
            # one of them changes later (`stale_dependencies`).
            detail["depends_on"] = depends
        if empty:
            detail["flags"] = sorted(set(unit.get("flags") or []) | {method})
        if unit.get("hypotheses"):
            from plexora.plugins.gating.server.autogate import hypotheses

            # The candidates, the looks and why they stopped (`hypotheses`).
            detail["hypotheses"] = hypotheses.provenance(unit)
        # What the viewer shows beside the gate under review: the partners the
        # decision drew on, its notes and what stays uncertain. Always set, so
        # a merge never keeps an earlier write's record.
        detail["review"] = self._review(unit, ds, state=state, method=method,
                                        confidence=confidence)
        row = {"status": "accepted", "method": method, "tier": tier,
               "confidence": confidence, "state": state, "gmm_proposal": unit.get("gmm"),
               "delta_fit": unit.get("delta_fit"), "delta_fraction": unit.get("delta_fraction"),
               "refinement_rounds": int(unit.get("rounds") or 0), "session_id": self.id,
               "principal": getattr(self.call.policy, "principal", None) or "agent"}
        if self.options["mode"] != "apply":
            unit["proposed"] = snapped_low
            provenance.record(ds.name, marker, **{**row, "status": "proposed",
                                                  "proposed_low": snapped_low},
                              detail=detail)
            return None
        current = [gate["low"], gate["high"]]
        if not any(k is not None and _same_pair(current, k)
                   for k in (unit.get("seen"), unit.get("written"))):
            unit["user_edited"] = True
            self.close(unit, "manual_review_recommended",
                       "the gate was changed in the viewer while the session was deciding "
                       "it; the user's gate is kept", unlooked="user_edit")
            return None
        if _same_pair(current, [snapped_low, snapped_high]):
            # Already the stored gate (a T1 gate confirmed by the audit sheet):
            # nothing to write, so no receipt that would undo to itself.
            unit["written"] = current
            provenance.record(ds.name, marker, **row, value_low=current[0],
                              value_high=current[1], written_low=current[0],
                              written_high=current[1], detail=detail)
            kept.session_wrote(ds, unit, before=current, after=current, session=self.id, tier=tier,
                               confidence=confidence)
            return None
        revision_before = model.revision(ds)
        try:
            before, after, revision_after = model.set_gate(ds, marker, snapped_low,
                                                           snapped_high, empty=no_cell)
        except model.GateLocked as exc:
            self.close(unit, "skipped_locked", str(exc), write=False)
            return None
        child = self._child(ds.name)
        receipt = make_receipt(
            child, changed=before != after, before=before, after=after,
            revision_before=revision_before, revision_after=revision_after,
            persistent_state="plugin_store:gating",
            undo_hint=gate_undo_hint(ds.name, marker, before, revision_after),
            extra={"parent_operation_id": self.record["operation_id"],
                   "gating_session": self.id, "marker": marker, "method": method,
                   "confidence": confidence})
        unit["written"] = [after["low"], after["high"]]
        unit.setdefault("receipts", []).append(receipt.operation_id)
        self.record.setdefault("receipts", []).append(receipt.operation_id)
        provenance.record(ds.name, marker, **row, value_low=after["low"],
                          value_high=after["high"], written_low=after["low"],
                          written_high=after["high"], operation_id=receipt.operation_id,
                          detail=detail)
        kept.session_wrote(ds, unit, before=[before["low"], before["high"]], after=unit["written"],
                           session=self.id, tier=tier, confidence=confidence)
        return receipt.operation_id

    def close(self, unit, state, reason, *, write=False, confidence=None, method=None,
              tier=None, low=None, proposed=None, unlooked=None):
        """Put a unit in a terminal state (writing `low` first when asked).

        `proposed` is the best threshold the evidence reached when it could
        not be accepted. A unit closed for review (`schemas.REVIEW_WRITE_STATES`)
        is written there anyway, tagged `needs_review` with confidence
        `manual_review` (`_review_gate`): every gated marker ends with a value.

        A judgement (`JUDGED_STATES`) on a unit no packet has shown is a bug
        in the path that made it, unless `unlooked` says why no look could
        settle it; it is logged (`closed_without_look`) and marked on the unit."""
        if state == "technically_failed":
            from plexora.plugins.gating.server.autogate import stain_link

            if stain_link.defer_failure(self, unit, {
                    "state": state, "reason": reason, "write": write, "confidence": confidence,
                    "method": method, "tier": tier, "low": low, "proposed": proposed,
                    "unlooked": unlooked}):
                return
            if stain_link.blocks_failure(unit):
                # Gating's whole-image check alone never fails a stain QC's
                # stain check read otherwise: on the owner's labels it failed
                # CD66b, CD11c, KLF2 and Rb, all real. A person decides.
                unit["stain_disputed"] = True
                state = "manual_review_recommended"
                reason = (f"{reason}; but {stain_link.said(unit)}: the two checks disagree, "
                          "so a person decides")
                confidence = None
                if proposed is None:
                    proposed = unit.get("candidate")
        if state in JUDGED_STATES and not unit.get("packets") and unlooked is None:
            unit["closed_unlooked"] = True
            self.log(event="closed_without_look",
                     unit=unit_key(unit["project"], unit["marker"]), state=state,
                     reason=reason)
        unit["reason"] = reason
        if proposed is not None:
            unit["proposed"] = float(proposed)
        if state in schemas.EMPTY_GATE_STATES and unit.get("seen") is not None:
            # A failed or all-negative marker gets its empty gate, so every
            # cell reads negative and the reason sits beside it.
            self.write(unit, None, method=EMPTY_GATE_METHOD[state], confidence=confidence,
                       state=state, tier=tier or "T2", empty=True)
            if unit["state"] in TERMINAL:     # locked, or edited meanwhile
                return
            write = False
            self._close_tail(unit, state, reason, confidence)
            return
        best = self._review_gate(unit, state, proposed)
        if not write and best is not None:
            # Every marker that is gated ends with a value: one the evidence
            # could not settle is written at the best gate it reached, tagged
            # for manual review, never left at its full range.
            write, low, method = True, best, REVIEW_METHOD
            confidence = "manual_review"
            unit["needs_review"] = True
        if write and low is not None:
            self.write(unit, low, method=method or "ai_accepted",
                       confidence=confidence or "low", state=state, tier=tier or "T2")
            if unit["state"] in TERMINAL:     # the write itself closed it (locked)
                return
        else:
            from plexora.plugins.gating.server.autogate import provenance

            try:
                ds = _data(self.call, unit["project"])
                if unit["marker"] in ds.table.markers and state not in (
                        "skipped_locked", "skipped_excluded", "skipped_no_marker",
                        "skipped_no_channel", "display_set"):
                    existing = provenance.read(ds.name).get(unit["marker"]) or {}
                    if existing.get("status") not in ("locked", "approved", "excluded"):
                        # A kept manual gate is recorded as the user's, so the
                        # next session skips it again instead of taking a
                        # proposal row for the agent's own work.
                        method = "manual" if state == "skipped_manual" else existing.get(
                            "method")
                        fields = {"state": state, "session_id": self.id,
                                  "confidence": confidence or state_confidence(state),
                                  "status": existing.get("status") or "proposed",
                                  "method": method, "gmm_proposal": unit.get("gmm")}
                        if proposed is not None:
                            fields["proposed_low"] = float(proposed)
                        provenance.record(ds.name, unit["marker"], **fields,
                                          detail={"reason": reason,
                                                  "flags": unit.get("flags"),
                                                  "question": unit.get("question"),
                                                  # A skipped or user-edited gate
                                                  # is the user's.
                                                  "review": None if state in
                                                  schemas.SKIPPED_STATES or method == "manual"
                                                  or unit.get("user_edited")
                                                  else self._review(
                                                      unit, ds, state=state, method=method,
                                                      confidence=fields["confidence"])})
            except Exception:  # provenance is a record, never a reason to fail
                pass
        self._close_tail(unit, state, reason, confidence)

    def _review(self, unit, ds, *, state, method, confidence):
        """The gate's review record (`explain.build`), or None when it cannot
        be built (logged): a record, never a reason to fail a write."""
        from plexora.plugins.gating.server.autogate import explain, views

        try:
            return explain.build(unit, state=state, method=method, confidence=confidence,
                                 channel_of=lambda m: views.image_channel(ds, m))
        except Exception as exc:
            self.log(event="review_note_error", unit=unit_key(unit["project"], unit["marker"]),
                     error=str(exc)[:200])
            return None

    def _review_gate(self, unit, state, proposed):
        """The gate a unit closed for review is written at: the proposal it
        reached, else its current candidate, the scored start or the Auto
        gate. None when it must not be written -- not a review state, the user
        changed the gate in the viewer (theirs stands), or nothing was ever
        estimated."""
        if state not in schemas.REVIEW_WRITE_STATES or unit.get("user_edited") \
                or unit.get("seen") is None:
            return None
        for value in (proposed, unit.get("candidate"), start_low(unit), unit.get("gmm")):
            if value is not None:
                return float(value)
        return None

    def _close_tail(self, unit, state, reason, confidence):
        unit["state"] = state
        unit.pop("last_manifest", None)
        if confidence:
            unit["confidence"] = confidence
        elif unit.get("confidence") is None:
            unit["confidence"] = state_confidence(state)
        self.log(event="closed", unit=unit_key(unit["project"], unit["marker"]),
                 state=state, reason=reason, confidence=unit.get("confidence"))
        from plexora.plugins.gating.server.autogate import cellcalls

        cellcalls.after_write(self, unit)
        try:
            self.reference_failed(unit)
        except Exception:  # the evidence graph is a guide; closing must not fail on it
            pass
        try:
            from plexora.plugins.gating.server.autogate import replan

            replan.after_close(self, unit)
        except Exception as exc:  # re-planning is a guide too; it is logged, never raised
            self.log(event="replan_error", unit=unit_key(unit["project"], unit["marker"]),
                     error=str(exc)[:200])

    def finalize(self, unit, *, method):
        """Accept the unit's current final threshold with the rule-table confidence.

        Never against a direction on record (`transitions` module docstring),
        nor with a failed check no look confirmed (`run_regression`): such a
        unit is closed for review instead, its gate written and tagged."""
        direction = unit.get("direction")
        if direction:
            self.close(unit, "insufficient_information",
                       f"the last look said the gate is too "
                       f"{'low' if direction == 'up' else 'high'} and no candidate was chosen; "
                       "written there for manual review", proposed=unit.get("candidate"))
            return
        failed = (unit.get("regression") or {}).get("failed") or []
        if failed and not unit.get("regression_confirmed"):
            # A gate its own whole-image checks failed is not accepted at low
            # confidence: written there for review (ImageLSP23362, 2026-10-28:
            # 11 of 15 markers accepted that way, every one wrong).
            self.close(unit, "manual_review_recommended",
                       f"failed its own checks ({', '.join(failed)}); written for manual "
                       "review", proposed=unit.get("candidate"))
            return
        from plexora.plugins.gating.server.autogate import cellcalls

        if unit.get("path") != "panel" and cellcalls.check(self, unit):
            # The classifier disagrees with this gate beside it: the cells it
            # flags get a look first (once per marker; `cellcalls.check`).
            return
        confidence = confidence_for(unit)
        state = state_for(confidence)
        tier = {"t1": "T1", "t2": "T2", "t3": "T3", "t4": "T4", "panel": "T2",
                "transfer": "T1", "budget": "T2"}.get(unit.get("path"), "T2")
        low = unit["candidate"]
        self.write(unit, low, method=method, confidence=confidence, state=state, tier=tier)
        if unit["state"] in TERMINAL:
            return
        unit["state"] = state
        unit["tier"] = tier
        unit.pop("last_manifest", None)
        # A reason on record says why the unit was looked at again, not why
        # it was accepted (LSP35766A Ecadherin, 2026-12-02: accepted from cell
        # panels with "the audit sheet row looked suspicious" as its reason).
        before = unit.get("reason")
        unit["reason"] = f"accepted at {tier}" + (
            f"; looked at again because {before}" if before else "")
        self.log(event="accepted", unit=unit_key(unit["project"], unit["marker"]),
                 state=state, confidence=confidence, low=unit.get("final"), tier=tier)
        cellcalls.after_write(self, unit)
        try:
            from plexora.plugins.gating.server.autogate import replan

            replan.after_accept(self, unit)
        except Exception as exc:
            self.log(event="replan_error", unit=unit_key(unit["project"], unit["marker"]),
                     error=str(exc)[:200])

    # -- regression (deterministic) --

    def run_regression(self, unit):
        ds = _data(self.call, unit["project"])
        partners = [{"partner": r["marker"], "gate": r["gate"], "relation": r["relation"]}
                    for r in unit.get("reference_gates") or []]
        prior = (unit.get("context") or {}).get("expected_fraction")
        anchor = start_low(unit)
        with self.timed("regression"):
            result = tableops.local_or_node(ds, "gating.autogate.regression", {
                "marker": unit["marker"], "final": unit["candidate"], "gmm": anchor,
                "prior": prior, "partners": partners, "high": unit.get("high"),
                # The band the looks walk, so a gate the lattice offered is never
                # failed for leaving the mixture's narrower one.
                "guard": (self.lattice_for(unit).get("guard")
                          if (unit.get("start") or {}).get("source") == "scoring" else None)})
        with self.timed("lineage"):
            result = self._with_lineage(unit, result, {p["partner"] for p in partners})
        if self.vision_first_on() and unit.get("own_seen"):
            # The looks placed it: the distribution's and spatial checks inform,
            # they do not fail it (`schemas.VISION_IGNORED_CHECKS`).
            kept = [f for f in result["failed"] if f not in schemas.VISION_IGNORED_CHECKS]
            if kept != list(result["failed"]):
                unit["vision_waived"] = sorted(set(result["failed"]) - set(kept))
                result = {**result, "failed": kept, "ok": not kept}
        unit["regression"] = {"ok": result["ok"], "failed": result["failed"],
                              "fraction": result["fraction"],
                              "checks": result["checks"],
                              "spatial_only": bool(result["failed"])
                              and set(result["failed"]) <= SPATIAL_CHECKS}
        m = unit.get("metrics") or {}
        col = profmod.column(ds, unit["marker"])
        if m.get("sd_bg"):
            unit["delta_fit"] = float(col.to_fit(unit["candidate"]) - col.to_fit(anchor))
            unit["delta_bg_sd"] = unit["delta_fit"] / m["sd_bg"]
            # In the units the candidates step in (`candidates.candidate_thresholds`):
            # the spread of the population the gate moved into.
            sd_into = m.get("sd_pos") if unit["delta_fit"] > 0 else m["sd_bg"]
            unit["delta_step_sd"] = unit["delta_fit"] / sd_into if sd_into else None
        n_gmm = col.n_positive(anchor)
        n_final = col.n_positive(unit["candidate"])
        unit["delta_fraction"] = (n_final - n_gmm) / col.n_finite if col.n_finite else None
        return result

    def lineage_purity(self, unit, low=None) -> list:
        """How pure the gate's positives are against every marker that should
        exclude them -- each exclusive relation the panel's tree gives the
        marker, stated or derived (`hierarchy.relations`: a subset inherits
        its parents' exclusions), whose partner this run gated at moderate or
        better. Computed here, not on the node (`bivariate.purity_excess`
        reads the columns through the table handle).

        Each row is {partner, derived, cross_lineage, at_gate, at_top, excess,
        prevalence, contaminated}: `prevalence` is the partner's share of all
        cells, and `contaminated` says even the brightest positives sit on the
        partner (`LINEAGE`) -- a population the self-calibrated excess cannot
        judge, because its top is as impure as its gate. Only across lineages
        (`cross_lineage`: the two share no parent in the tree -- PD1 within
        CD45 against SOX10): siblings of one lineage (CD8 and CD4 within CD3)
        light each other in a dense aggregate, and their overlap is spill, not
        a population that is not there."""
        from plexora.plugins.gating.server.autogate import bivariate, context, hierarchy

        ds = _data(self.call, unit["project"])
        low = unit.get("candidate") if low is None else low
        if low is None:
            return []
        panel = self.panel_for(unit["project"])
        book = self.ledger(unit["project"], without=unit)
        markers = set(ds.table.markers)

        def lineage(marker):
            return {marker} | {r["marker"] for r in hierarchy.relations(panel, marker)
                               if r["relation"] == "subset" and r["direction"] == "forward"}

        own = lineage(unit["marker"])
        out = []
        for rel in hierarchy.relations(panel, unit["marker"]):
            # Every exclusion the tree gives, low ones too: a low one (PD1, a
            # moderate subset of CD45, inherits CD45's SOX10 exclusion at low)
            # only ever raises a question (`replan`), and the push below
            # takes moderate or better.
            if rel["relation"] != "exclusive" or rel["direction"] != "forward":
                continue
            entry = book.get(rel["marker"]) or {}
            if entry.get("grade") not in hierarchy.RELIABLE or entry.get("gate") is None \
                    or rel["marker"] not in markers:
                continue
            try:
                purity = bivariate.purity_excess(ds, unit["marker"], float(low), rel["marker"],
                                                 float(entry["gate"]), relation="exclusive",
                                                 min_top=LINEAGE["min_top"])
            except Exception:
                purity = None
            if purity is None:
                continue
            prevalence = float(profmod.column(ds, rel["marker"]).fraction(entry["gate"]) or 0.0)
            cross = not (own & lineage(rel["marker"]))
            contaminated = cross and purity["at_top"] >= LINEAGE["contaminated_top"] and \
                purity["at_top"] >= LINEAGE["contaminated_vs_prevalence"] * prevalence
            out.append({"partner": rel["marker"], "derived": bool(rel["derived"]),
                        "confidence": rel["confidence"], "cross_lineage": cross,
                        **{k: round(v, 4) if isinstance(v, float) else v
                           for k, v in purity.items()},
                        "prevalence": round(prevalence, 4), "contaminated": bool(contaminated)})
        return out

    def _with_lineage(self, unit, result, checked):
        """The regression's result with the lineage rows added: an excess
        against an exclusive partner the node did not check fails `partners`
        (so the purity push applies), and a contaminated population fails a
        `lineage` check of its own."""
        from plexora.plugins.gating.server.autogate import bivariate, context, regression

        try:
            rows = self.lineage_purity(unit)
        except Exception as exc:
            self.log(event="lineage_error", unit=unit_key(unit["project"], unit["marker"]),
                     error=str(exc)[:200])
            return result
        unit["lineage"] = rows
        result = {**result, "checks": [dict(c) for c in result.get("checks") or []],
                  "failed": list(result.get("failed") or [])}
        worse = [r for r in rows if r["partner"] not in checked
                 and context.CONFIDENCE_RANK.get(r.get("confidence"), 0) >= 1
                 and r["n_top"] >= bivariate.THRESHOLDS["control_min_cells"]
                 and r["excess"] > regression.THRESHOLDS["partner_tolerance"]]
        if worse:
            for check in result["checks"]:
                if check["name"] == "partners":
                    check["ok"] = False
                    check["value"] = list(check.get("value") or []) + [
                        {"relation": "exclusive", **r} for r in worse]
            if "partners" not in result["failed"]:
                result["failed"].append("partners")
        contaminated = [r for r in rows if r["contaminated"]]
        if contaminated and not unit.get("lineage_ack"):
            worst = max(contaminated, key=lambda r: r["at_top"])
            unit["lineage_contamination"] = worst
            result["checks"].append({"name": "lineage", "ok": False, "value": contaminated,
                                     "limit": dict(LINEAGE)})
            result["failed"].append("lineage")
        result["ok"] = not result["failed"]
        return result

    def close_contaminated(self, unit):
        """Close a unit whose brightest positives sit on an exclusive lineage
        for review, and say so (`replan` puts it to the agent)."""
        c = unit["lineage_contamination"]
        self.close(unit, "manual_review_recommended",
                   f"even the brightest {unit['marker']} positives sit on {c['partner']}, which "
                   f"should exclude them ({c['at_top']:.0%} of them, against {c['prevalence']:.0%} "
                   "of all cells): the whole population is suspect",
                   proposed=unit.get("candidate"))

    def lineage_screen(self, unit) -> None:
        """Before the first look: whether the population's brightest cells sit
        on an exclusive lineage, recorded (`lineage_suspect`) and nothing more.
        The looks gate the marker as any other; a population still on that
        lineage at the regression is shown on the whole image before anything
        closes it (`lineage_by_eye`). It used to close the unit for review
        here: lsp35766_p193 CD8a (2026-10-18) ended at its scored start with no
        look, on a low-confidence exclusion (CD11b, derived through CD3), and
        the whole-image check replan sent it to later called its signal real.
        Once per unit."""
        if unit.get("lineage_screened") or unit.get("lineage_ack") \
                or (unit.get("used") or {}).get("packets"):
            return
        unit["lineage_screened"] = True
        try:
            rows = self.lineage_purity(unit)
        except Exception as exc:
            self.log(event="lineage_error", unit=unit_key(unit["project"], unit["marker"]),
                     error=str(exc)[:200])
            return
        unit["lineage"] = rows
        contaminated = [r for r in rows if r["contaminated"]]
        if contaminated:
            unit["lineage_suspect"] = max(contaminated, key=lambda r: r["at_top"])
            self.log(event="lineage_suspect", unit=unit_key(unit["project"], unit["marker"]),
                     before_look=True, **unit["lineage_suspect"])

    def lineage_by_eye(self, unit) -> bool:
        """A gated population whose brightest cells still sit on an exclusive
        lineage gets one whole-image look (`qc_confirm`) before anything
        closes it: a real stain keeps the gate its looks reached
        (`replan.after_whole_image`), an empty or failed one closes on that
        picture. False -- the review close then stands on that look -- when a
        whole-image look has judged it already, or there is no gate to show."""
        from plexora.plugins.gating.server.autogate import replan

        if unit.get("whole_image") is not None:
            return False
        return replan.check_whole_image(self, unit)

    def _to_panel(self, unit):
        """`cell_panel` for a unit the candidates engine decides (its first
        look, or a look reopened since its panels closed), None to keep the
        classic look: a conditional gate, or a lattice with one candidate."""
        from plexora.plugins.gating.server.autogate import hypotheses

        if not hypotheses.active(self, unit):
            return None
        state = unit.get("hypotheses")
        if state is not None and state.get("status") is not None:
            unit.setdefault("hypotheses_history", []).append(state)
            unit.pop("hypotheses")
        hypotheses.start(self, unit)
        if not hypotheses.active(self, unit):
            return None
        unit["state"] = "awaiting_panel"
        return "cell_panel"

    def settle(self, unit):
        """Advance a unit through every deterministic step it is waiting on."""
        if unit["state"] == "awaiting_regression" and unit.get("path") == "panel":
            from plexora.plugins.gating.server.autogate import hypotheses

            hypotheses.settle(self, unit)
            return
        if unit["state"] == "awaiting_regression":
            result = self.run_regression(unit)
            if "lineage" in result["failed"]:
                if not self.lineage_by_eye(unit):
                    self.close_contaminated(unit)
                return
            if result["ok"] or unit.get("regression_confirmed"):
                self.finalize(unit, method=unit.get("method") or "ai_accepted")
            elif self.purity_capped(unit, result):
                self.finalize(unit, method=unit.get("method") or "ai_accepted")
            elif not self.purity_push(unit, result):
                unit["state"] = "regression_confirm"

    def purity_capped(self, unit, result) -> bool:
        """After the one purity push, purity failing again and nothing else
        closes the gate for review (`finalize`: a failed check not confirmed
        by eye) instead of asking for a whole-image look: on
        lsp11385_2 32 of 44 such looks said "holds", on the PCA benchmark 42
        of 62, and none of the PCA's other answers improved a gate (its
        "too low" moved Ecad away; its "artifact" closed a real CD8a). A
        spatial check failing too still gets the look: edge bands show there."""
        if not unit.get("purity_pushed") or set(result.get("failed") or ()) != {"partners"}:
            return False
        unit["purity_capped"] = True
        self.log(event="purity_capped", unit=unit_key(unit["project"], unit["marker"]),
                 candidate=unit.get("candidate"))
        return True

    def purity_push(self, unit, result) -> bool:
        """A gate whose positives are less pure against a partner than its
        own brightest positives (`regression`'s `partners` check) is too low:
        sent up the lattice once, by code, to the candidates a look then
        judges row by row. Only when nothing but purity (and the spatial
        checks a purity miss drags along) failed; a second failure of purity
        alone closes it for review (`purity_capped`), any other goes to the
        whole-image look. Not a look's direction, so the
        oscillation guard (`transitions._to_t4`) never counts it."""
        failed = set(result.get("failed") or [])
        if "partners" not in failed or not failed <= PURITY_PUSHABLE \
                or unit.get("purity_pushed") or unit.get("condition") \
                or int(self.options["max_tier"]) < 4 or not self.rounds_left(unit):
            return False
        unit["purity_pushed"] = True
        unit.setdefault("code_moves", []).append("up:purity")
        unit["direction"] = "up"
        unit["magnitude"] = None
        unit["span_from"] = unit["candidate"]
        unit["state"] = "awaiting_t4"
        self.log(event="purity_push", unit=unit_key(unit["project"], unit["marker"]),
                 candidate=unit["candidate"],
                 partners=next((c.get("value") for c in result.get("checks") or []
                                if c["name"] == "partners"), None))
        return True

    # -- budget --

    def rounds_left(self, unit) -> bool:
        """Whether the unit may have another round of candidates."""
        limit = ENGINE["t4_rounds"] * (1 + int(unit.get("extensions") or 0))
        return int(unit.get("rounds", 0)) < limit

    def close_at_limit(self, unit, why, because):
        """Stopped short of a conclusion: flagged for manual review, the best
        gate the evidence reached written and tagged `needs_review`."""
        unit.pop("limit_request", None)
        proposed = unit.get("candidate")
        where = "" if proposed is None else f" the best gate reached ({proposed:.4g}) is " \
            "written for manual review;"
        self.close(unit, "manual_review_recommended",
                   f"stopped at {schemas.LIMIT_WORDS.get(why, why)} before a confident "
                   f"conclusion ({because});{where} a person should judge this marker",
                   proposed=proposed)

    # -- references --

    def references_ready(self, unit):
        """The unit's usable references, refreshed from what this run has
        gated (accepted at moderate or better) and from gates the user set and
        the run kept (skipped as manual or locked). Stored on the unit as
        `reference_gates` and returned."""
        refs, panel, grades = self._references_with_basis(unit)
        unit["reference_gates"] = refs
        self.plan_evidence(unit, panel=panel, grades=grades)
        return unit["reference_gates"]

    def _references(self, unit):
        """`references_ready` without storing them or planning evidence (what
        `ledger_fingerprint` hashes, so a packet out in parallel is stale
        exactly when its references would change)."""
        return self._references_with_basis(unit)[0]

    def _references_with_basis(self, unit):
        """(references, panel, grades): the ledger's graded gates of the image,
        failures excluded, as `context.references_for` picks among them."""
        from plexora.plugins.gating.server.autogate import context

        panel = self.panel_for(unit["project"])
        book = self.ledger(unit["project"], without=unit)
        grades = {m: e["grade"] for m, e in book.items()}
        refs = context.references_for(panel, unit["marker"], grades)
        return ([{"marker": r["marker"], "relation": r["relation"], "gate": book[r["marker"]]["gate"],
                  "confidence": r["grade"], "weight": r["weight"], "derived": r["derived"]}
                 for r in refs if book[r["marker"]]["gate"] is not None], panel, grades)

    def task_of(self, kind, units):
        """A look at candidates that is a classifier check is its own task,
        `gating.classifier_check` (`tasks.yaml`), so its model is set apart
        from the candidate look's. A cell panel read again is the task of
        that reading, `gating.panel_reader_<n>` (`hypotheses.rereads`): a
        worker of its own, which never read the picture."""
        from plexora.ai import tasks
        from plexora.plugins.gating.server.autogate import cellcalls, hypotheses, second_verdict

        if kind == "t4_candidates" and any(cellcalls.pending(u) for u in units or ()):
            return tasks.task_for(self.MODULE, kind, check="classifier")
        if kind == "cell_panel":
            read = max((hypotheses.read_due(u) for u in units or ()), default=1)
            if read > 1:
                return tasks.task_for(self.MODULE, kind, check=f"reader_{read}")
        if kind == "stain_check":
            # A stain picture read again: `gating.stain_reader_<n>`, a worker
            # that never saw it (`stain_link`).
            read = max((int((u.get("stain") or {}).get("read") or 1) for u in units or ()),
                       default=1)
            if read > 1:
                return tasks.task_for(self.MODULE, kind, check=f"reader_{read}")
        if kind in second_verdict.CHECK_KINDS:
            # A whole-image check answered again: `gating.image_reader_<n>`.
            read = max((second_verdict.read_due(u, kind) for u in units or ()), default=1)
            if read > 1:
                return tasks.task_for(self.MODULE, kind, check=f"reader_{read}")
        return super().task_of(kind, units)

    @staticmethod
    def _one_reading(strip):
        """The strip's units waiting for one and the same reading of it
        (`second_verdict`): a strip read again goes out as it was, before
        rows that have not been read yet join a strip of their own."""
        from plexora.plugins.gating.server.autogate import second_verdict

        if not strip:
            return strip
        read = max(second_verdict.read_due(u, "t1_strip") for u in strip)
        return [u for u in strip if second_verdict.read_due(u, "t1_strip") == read]

    def panel_for(self, project):
        """The image's panel context with the session's biology laid over it
        (`biology.overlay`: the tissue's and disease's relations, for this
        session only)."""
        from plexora.plugins.gating.server.autogate import biology, context

        return biology.overlay(context.for_project(_data(self.call, project)),
                               self.record.get("biology"))

    def ledger(self, project, *, without=None):
        """{marker: {grade, why, state, gate}}: what each gate of the image
        has earned as evidence (`hierarchy.grade`). Failures stay here for
        the whole run, so no later marker leans on them."""
        from plexora.plugins.gating.server.autogate import hierarchy

        return hierarchy.ledger([u for u in self.units_of(project) if u is not without])

    def plan_evidence(self, unit, *, panel=None, grades=None):
        """Store on the unit its place in the hierarchy and the evidence it
        may lean on (`hierarchy.plan`): what its packets say and what the
        look's channels are chosen from."""
        from plexora.plugins.gating.server.autogate import context, hierarchy

        if panel is None:
            panel = self.panel_for(unit["project"])
        if grades is None:
            grades = {m: e["grade"] for m, e in
                      self.ledger(unit["project"], without=unit).items()}
        unit["evidence_plan"] = hierarchy.plan(panel, hierarchy.build(panel), unit["marker"],
                                               grades)
        return unit["evidence_plan"]

    def evidence_gates(self, unit):
        """{marker: (gate, grade)}: every marker of the unit's image this run
        decided, graded by `hierarchy.grade` as a scored start reads it
        (`_scoring_grade`) -- failed ones included, so the selection can say
        it avoided them. The scoring's partners, wider than the two references
        a look plots."""
        return {m: (e["gate"], self._scoring_grade(e))
                for m, e in self.ledger(unit["project"], without=unit).items()
                if e["grade"] != "pending"}

    @staticmethod
    def _scoring_grade(entry) -> str:
        """A ledger entry's grade as a scored start reads it. A gate closed
        for manual review counts as `low`, not `failed`: down-weighted, and
        leading a start only where no reliable partner of the same kind is
        (`hierarchy.select`, `scoring.score`). Such a gate is most often near
        right, and without it a marker can be left with no positive partner
        at all -- LSP23406, CD45 closed for review at 5.85 (6.02 accepted in
        another run): CD11c and CD163 started from their distributions, 5.78
        and 6.26, where co-expression with CD45 gives 5.55 and 5.98. Replayed
        on LSP23362's two runs, where a reliable partner was always there, no
        start moved. A gate that failed QC or found no positives stays
        `failed` (`_carrier_grade` draws the same line); the references a
        look plots are graded as before."""
        if entry["grade"] != "failed" or entry.get("gate") is None \
                or entry.get("state") in ("technically_failed", "no_positive_population"):
            return entry["grade"]
        return "low"

    def propose(self, unit, *, rescore=False):
        """Score the unit's candidate thresholds (`scoring.score`) before its
        first look, and start from the proposal: the cells every later look is
        shown are chosen around the start, so a start in the background (a
        mixture that split off noise) is one no look can recover from. The
        Auto gate stays on the unit (`gmm`) and among the candidates.

        Once per unit; `rescore` again (a look said the marker is continuous,
        so it is scored as one). Never moves a conditional gate."""
        from plexora.plugins.gating.server.autogate import context, scoring

        if unit.get("condition") or unit.get("gmm") is None:
            return None
        if unit.get("scoring") is not None and not rescore:
            return unit["scoring"]
        ds = _data(self.call, unit["project"])
        panel = self.panel_for(unit["project"])
        partners = scoring.evidence_partners(panel, unit["marker"], self.evidence_gates(unit))
        try:
            result = scoring.score(ds, unit["marker"], gmm=unit["gmm"],
                                   separation_d=(unit.get("metrics") or {}).get("d"),
                                   partners=partners, continuous=bool(unit.get("continuous")))
        except Exception as exc:  # the look still has the Auto gate to start from
            unit["scoring"] = {"version": scoring.VERSION, "error": str(exc)[:200],
                               "candidates": []}
            return unit["scoring"]
        unit["scoring"] = compact_scoring(result, partners)
        self.plan_evidence(unit, panel=panel)
        proposal = result.get("proposal")
        unit.pop("lattice", None)
        if proposal is None:
            unit["start"] = {"source": "gmm", "low": unit["gmm"]}
            self.carrier_start(unit, ds)
            self.observed_start(unit, ds)
            self.vision_start(unit, ds)
            return unit["scoring"]
        if unit.get("judged") or unit.get("judged_rows"):
            # A rescore after a look (the marker turned out continuous) never
            # crosses a row a look judged (`judged_limits`).
            proposal = self.clamp_to_judged(unit, ds, float(proposal), why="rescore")
        unit["start"] = {"source": "scoring", "low": float(proposal),
                         "basis": result.get("proposal_source"),
                         "leading": result.get("leading")}
        unit["candidate"] = float(proposal)
        unit["source"] = "scoring"
        self.log(event="scored", unit=unit_key(unit["project"], unit["marker"]),
                 proposal=float(proposal), gmm=unit["gmm"],
                 basis=result.get("proposal_source"), leading=result.get("leading"))
        self.carrier_start(unit, ds)
        self.observed_start(unit, ds)
        self.vision_start(unit, ds)
        return unit["scoring"]

    def _gated(self, ds, marker, low) -> dict:
        """{marker, low, high, n}: a gate this run holds and the cells it
        calls (the plain rule, QC-kept cells)."""
        from plexora.agent import gate_rule
        from plexora.plugins.gating.server.autogate import cells as cellmod

        column = profmod.column(ds, marker).sorted32
        if len(column) == 0:
            # QC leaves every cell of this marker out (a failed channel): a
            # gate on it holds no cells. Callers skip such a marker
            # (`_drawn_grade`); this keeps a stray call from indexing nothing.
            return {"marker": marker, "low": float(low), "high": float(low), "n": 0}
        high = float(column[-1])
        v = cellmod.values(ds, marker)
        n = int((gate_rule.passes(v, float(low), high) & np.isfinite(v)).sum())
        return {"marker": marker, "low": float(low), "high": high, "n": n}

    @staticmethod
    def _carrier_grade(entry) -> str | None:
        """The grade a gate of this run is drawn on with as a carrier, or
        None. Unlike a reference, a gate closed for manual review still
        serves (`review`): the whole population stands beside it in the
        start, and a split its errors make fails the cleaning test. A gate
        that failed outright or found no positives is written at the
        column's maximum and holds no carrier cells."""
        grade = entry.get("grade")
        if grade in (None, "pending") or entry.get("gate") is None \
                or entry.get("state") in ("technically_failed", "no_positive_population"):
            return None
        return "review" if grade == "failed" else grade

    def _drawn_grade(self, ds, marker, entry) -> str | None:
        """`_carrier_grade`, and None when QC leaves the marker no cell to
        draw on: lsp35766_p193_2's CD21, a channel QC failed outright, closed
        for review at its start and was then read as a carrier and an
        exclusive lineage -- an empty column, and every later look failed."""
        grade = self._carrier_grade(entry)
        if grade is None or len(profmod.column(ds, marker).sorted32) == 0:
            return None
        return grade

    def carrier_populations(self, unit, ds, rule) -> dict | None:
        """A state marker's carriers (`context.carriers_for`) and, of those
        this run has gated (`_carrier_grade`) whose cleaned cells carry the
        marker more often than the average cell (`bivariate.
        carrier_enrichment` above `rule["min_enrichment"]`, at the marker's
        Auto gate), the `rule["top"]` holding the most of its positives:
        {listed, chosen: [{marker, source, low, high, n, grade, n_clean,
        positives, share, enrichment}], skipped, climbed}. When none of the
        narrowest carries it, the wider stated carriers are tried narrowest
        first (`context.wider_carriers`, named in `climbed`) until one
        does. Without an Auto gate or
        start to count positives at, the most cells. None when it has no
        carriers. Frozen on the unit: every look draws from these gates."""
        from plexora.plugins.gating.server.autogate import bivariate, context

        panel = self.panel_for(unit["project"])
        listed = context.carriers_for(panel, unit["marker"])
        if not listed:
            return None
        book = self.ledger(unit["project"], without=unit)
        low = unit.get("gmm")
        if low is None:
            low = (unit.get("start") or {}).get("low")
        rows, skipped = [], []

        def test(carrier):
            entry = book.get(carrier["marker"]) or {}
            grade = self._drawn_grade(ds, carrier["marker"], entry)
            if grade is None:
                skipped.append({"marker": carrier["marker"], "why": (
                    "QC leaves it no cell to draw on"
                    if self._carrier_grade(entry) is not None
                    else f"no gate to draw on ({entry['state']})" if entry.get("state")
                    else "not gated in this run")})
                return
            row = {**carrier, **self._gated(ds, carrier["marker"], entry["gate"]), "grade": grade}
            if low is not None:
                row.update(bivariate.carrier_enrichment(
                    ds, unit["marker"], float(low), row,
                    exclusives=self._excluded_lineages(ds, unit["project"], carrier["marker"],
                                                       book)))
                if row["enrichment"] is None \
                        or row["enrichment"] <= float(rule["min_enrichment"]):
                    skipped.append({"marker": carrier["marker"], "why": (
                        "its cells carry it no more often than the average cell "
                        f"(x{row['enrichment'] or 0:.2f} once cleaned)")})
                    return
            rows.append(row)

        for carrier in listed:
            test(carrier)
        climbed = []
        if low is not None and not rows:
            # None of the narrowest carries it: climb to the wider stated ones, narrowest
            # first (PD-1: CD3, then CD45), and stop at the first that does.
            for carrier in context.wider_carriers(panel, unit["marker"]):
                climbed.append(carrier["marker"])
                test(carrier)
                if rows:
                    break
        most = (lambda r: -r["positives"]) if low is not None else (lambda r: -r["n"])
        chosen = sorted(rows, key=most)[:int(rule["top"])]
        listed = listed + [c for c in context.wider_carriers(panel, unit["marker"])
                           if c["marker"] in climbed]
        return {"listed": listed, "chosen": chosen, "skipped": skipped, "climbed": climbed}

    def _excluded_lineages(self, ds, project, marker, book) -> list:
        """The gated lineages `marker` excludes (the panel's exclusions,
        stated or derived, at moderate or above; gates as `_carrier_grade`
        takes them). A carrier's are cleaned out of its cells; a state
        marker's are the controls its carrier splits must not recur in."""
        from plexora.plugins.gating.server.autogate import context, hierarchy

        out = {}
        for rel in hierarchy.relations(self.panel_for(project), marker):
            entry = book.get(rel["marker"]) or {}
            if rel["relation"] != "exclusive" or rel["marker"] in out \
                    or context.CONFIDENCE_RANK.get(rel["confidence"], 0) < 1 \
                    or self._drawn_grade(ds, rel["marker"], entry) is None:
                continue
            out[rel["marker"]] = self._gated(ds, rel["marker"], entry["gate"])
        return list(out.values())

    def _marker_controls(self, ds, project, marker, listed, book, *, low=None, chosen=(),
                         bar=1.0) -> list:
        """The lineages a state marker's carrier splits must not recur in:
        gated lineages every listed carrier excludes (moderate or above),
        other than the carriers and the marker's own partners, whose cells
        -- cleaned of the `chosen` carriers' -- carry it less often than the
        average cell (`bivariate.carrier_enrichment` below `bar` at `low`,
        the marker's Auto gate). The carriers are where the marker is
        common, so a lineage none of them can be is one it is not common in;
        but one that still carries it splits where the stain does, like a
        carrier (LSP23362 PD-L1: the T cells, x1.6 once cleaned, split at
        6.21 and 6.30 beside the CD11c and CD68 cells' 6.28 and 6.26). The
        marker's own exclusions are no test: derived through one carrier,
        they are low (PD-1 excludes Pan-CK via CD3), and a review states one
        only now and then (LSP23362 arm 5: none, and PD-1's T-cell split at
        6.45 -- the CD68 cells' too, x0.30 -- passed)."""
        from plexora.plugins.gating.server.autogate import bivariate, context, hierarchy

        panel = self.panel_for(project)
        carriers = {c["marker"] for c in listed}
        if not carriers:
            return []

        def excluded_by(carrier):
            return {r["marker"] for r in hierarchy.relations(panel, carrier)
                    if r["relation"] == "exclusive"
                    and context.CONFIDENCE_RANK.get(r["confidence"], 0) >= 1}

        common = set.intersection(*(excluded_by(c) for c in carriers))
        own = {r["marker"] for r in hierarchy.relations(panel, marker)
               if r["relation"] != "exclusive"}
        out = []
        for other in panel.get("markers") or ():
            entry = book.get(other) or {}
            if other not in common or other in carriers or other in own \
                    or self._drawn_grade(ds, other, entry) is None:
                continue
            gate = self._gated(ds, other, entry["gate"])
            if low is not None:
                found = bivariate.carrier_enrichment(ds, marker, float(low), gate,
                                                     exclusives=list(chosen))
                if found["enrichment"] is None or found["enrichment"] >= bar:
                    continue
                gate["enrichment"] = found["enrichment"]
            out.append(gate)
        return out

    def carrier_start(self, unit, ds):
        """Engine v2, a state marker with carriers this run has gated: the
        start beside the whole population's.

        Each chosen carrier's split (`bivariate.carrier_fit`: the marker
        inside the carrier's cells, cleaned of the lineages it excludes,
        usable only when it holds on cleaning, on drawing the cells again
        and in none of the lineages the marker excludes) joins the scored
        candidates (`carrier:<marker>`, a lattice point the reads can
        choose), and the start becomes the median of today's start, the
        Auto gate and every usable split: where the whole population and the
        carrier lineages agree, never the carriers' value alone (LSP23362
        FOXP3: 5.86, the Auto gate 6.32, 6.60 inside the CD4 cells and 6.71
        inside the T cells -> 6.46). No usable split: the start stands.
        Recorded with every input on the unit (`carriers`, `start.carriers`)."""
        from plexora.plugins.gating.server.autogate import bivariate, hypotheses

        rule = hypotheses.PARAMS.get("carriers")
        if not rule or not schemas.panel_engine(self.options["engine"]) \
                or unit.get("condition"):
            return
        found = self.carrier_populations(unit, ds, rule)
        if found is None:
            return
        book = self.ledger(unit["project"], without=unit)
        auto = unit.get("gmm")
        if auto is None:
            auto = (unit.get("start") or {}).get("low")
        controls = self._marker_controls(ds, unit["project"], unit["marker"],
                                         found["listed"], book, low=auto, chosen=found["chosen"],
                                         bar=float(rule["min_enrichment"]))
        for carrier in found["chosen"]:
            carrier["fit"] = bivariate.carrier_fit(
                ds, unit["marker"], carrier,
                exclusives=self._excluded_lineages(ds, unit["project"], carrier["marker"], book),
                controls=controls, min_cells=int(rule["min_cells"]),
                stable=float(hypotheses.PARAMS["tolerance"]), resamples=int(rule["resamples"]),
                sure=float(hypotheses.PARAMS["resolve_p"]), seed=int(self.options["seed"]))
        unit["carriers"] = found
        usable = [c for c in found["chosen"] if c["fit"].get("usable")]
        candidates = (unit.get("scoring") or {}).setdefault("candidates", []) \
            if unit.get("scoring") is not None else []
        for carrier in usable:
            cid = f"carrier:{carrier['marker']}"
            if not any(c.get("id") == cid for c in candidates):
                candidates.append({"id": cid, "family": "carrier", "low": carrier["fit"]["low"],
                                   "fraction": None, "score": None, "components": {}})
        start = unit.get("start") or {}
        low = start.get("low")
        if low is None or not usable:
            found["start"] = {"unchanged": "no carrier split usable" if low is not None
                              else "no start"}
            return
        inputs = [float(low), float(unit["gmm"]), *(float(c["fit"]["low"]) for c in usable)]
        median = float(np.median(inputs))
        if unit.get("judged") or unit.get("judged_rows"):
            median = self.clamp_to_judged(unit, ds, median, why="carriers")
        found["start"] = {"inputs": [round(v, 4) for v in inputs], "before": float(low),
                          "low": median}
        unit.pop("lattice", None)
        if abs(median - float(low)) > 1e-9:
            unit["start"] = {**start, "low": median, "carriers": found["start"]}
            unit["candidate"] = median
        self.log(event="carrier_start", unit=unit_key(unit["project"], unit["marker"]),
                 before=float(low), start=median, inputs=found["start"]["inputs"],
                 carriers=[c["marker"] for c in usable])

    def observed_start(self, unit, ds):
        """With observations on and dim cells the contrast check saw stained
        (`observed_for`'s `dim_anchor`): the anchor joins the scored
        candidates (`obs:dim`, a lattice point a look at candidates can
        test), and a start above it comes down to it -- never below the
        background's onset, never across a row a look judged. The looks
        still decide; this only gives them the dim cells to judge."""
        from plexora.plugins.gating.server.autogate import lattice as latmod

        seen = self.observed_for(unit) if self.observations_on() else None
        if not seen or seen["dim_anchor"] is None:
            self.note_observed(unit)
            return
        anchor = float(seen["dim_anchor"])
        scoring = unit.get("scoring") or {}
        candidates = scoring.setdefault("candidates", [])
        if not any(c.get("id") == "obs:dim" for c in candidates):
            candidates.append({"id": "obs:dim", "family": "obs", "low": anchor,
                               "fraction": None, "score": None, "components": {}})
        start = unit.get("start") or {}
        low = start.get("low")
        onset = next((float(c["low"]) for c in candidates
                      if latmod.family(c.get("id", "")) == "onset" and c.get("low") is not None),
                     None)
        # Vision first: the dim cells the check saw are not held at the
        # background's onset, which a dim population's shoulder sits inside.
        floor = anchor if onset is None or self.vision_first_on() else max(anchor, onset)
        if low is not None and floor < float(low):
            if unit.get("judged") or unit.get("judged_rows"):
                floor = self.clamp_to_judged(unit, ds, floor, why="observed")
            if floor < float(low):
                unit["start"] = {**start, "low": floor, "observed": "dim", "before": float(low)}
                unit["candidate"] = floor
                unit.pop("lattice", None)
                self.log(event="observed_start", unit=unit_key(unit["project"], unit["marker"]),
                         before=float(low), start=floor, anchor=anchor, onset=onset)
        self.note_observed(unit)

    def clamp_to_judged(self, unit, ds, low, *, why):
        """`low` clipped so it crosses no row a look judged -- a first look's
        rows (`judged_rows`) or a look at candidates' intervals (`judged`):
        one called `own_stain` keeps a gate below it, one called `unstained`
        or `neighbour_only` above it (`judged_limits`, relative to the
        unit's current candidate) -- and the clip logged. The rule for every
        refit code makes after a look (a conditional refit, a rescore)."""
        judged = list(unit.get("judged") or []) + list(unit.get("judged_rows") or [])
        if not judged or unit.get("candidate") is None:
            return low
        col = profmod.column(ds, unit["marker"])
        lo, hi = judged_limits({**unit, "judged": judged}, col)
        fit = float(col.to_fit(low))
        clipped = min(max(fit, lo), hi)
        if clipped == fit:
            return low
        out = float(col.from_fit(clipped))
        unit.setdefault("clamps", []).append({"why": why, "from": float(low), "to": out})
        self.log(event="clamped", unit=unit_key(unit["project"], unit["marker"]), why=why,
                 proposed=float(low), to=out)
        return out

    def defer_for_children(self, unit) -> bool:
        """Whether a unit waits, before its first look, for its children.

        The hierarchy runs both ways: a parent whose own evidence is weak
        (no robust partner curve, a poorly separated mixture) and whose
        children (markers whose positives are a subset of its own) are still
        open is set aside until they close, then re-scored with them -- their
        positives say where its own begin (`scoring`, `children`). Once per
        unit, never after a look, and never on a child that waits on the
        user, so it cannot stall the run."""
        from plexora.plugins.gating.server.autogate import profile as profmod

        deferred = unit.get("deferred")
        if deferred == "resumed" or (unit.get("used") or {}).get("packets"):
            return False
        if deferred is None:
            scoring_ = unit.get("scoring") or {}
            weak = scoring_.get("basis") != "coexpression" and \
                ((unit.get("metrics") or {}).get("d") or 0.0) < profmod.THRESHOLDS["weak_d"]
            if not weak or not self.options["defer_parents"]:
                unit["deferred"] = "resumed"
                return False
        # A state marker is never a child to wait for: its positives are not
        # this parent's evidence, and it waits for its carriers -- this parent
        # among them -- so a weak CD3 would let PD-1 run with CD3 pending.
        entries = (self.panel_for(unit["project"]) or {}).get("entries") or {}
        children = {c for c in (unit.get("evidence_plan") or {}).get("children") or ()
                    if (entries.get(c) or {}).get("role") not in ("state", "signalling")}
        waiting = {u["marker"] for u in self.waiting_for_user()}
        open_ = [u["marker"] for u in self.units_of(unit["project"])
                 if u["marker"] in children and u["marker"] not in waiting
                 and (u["state"] in ASKS or u["state"] in ("pending", "awaiting_regression"))]
        if open_ and deferred is None:
            unit["deferred"] = "waiting"
            self.log(event="deferred", unit=unit_key(unit["project"], unit["marker"]),
                     waiting_for=sorted(open_))
            return True
        if open_:
            return True
        if deferred == "waiting":
            unit["deferred"] = "resumed"
            self.propose(unit, rescore=True)
            self.log(event="resumed", unit=unit_key(unit["project"], unit["marker"]),
                     proposal=(unit.get("start") or {}).get("low"))
            return False
        unit["deferred"] = "resumed"
        return False

    def reference_failed(self, unit):
        """A unit closed with a gate no one may lean on (`hierarchy.grade`
        failed): every open unit of its image that has not been looked at yet
        and was scored against it is re-scored without it; one already past
        its first look or closed records that it stood on a failed gate."""
        from plexora.plugins.gating.server.autogate import hierarchy

        grade_, _why = hierarchy.grade(unit)
        if grade_ != "failed":
            return
        marker = unit["marker"]
        for other in self.units_of(unit["project"]):
            if other is unit:
                continue
            leaned = {p["marker"] for p in (other.get("scoring") or {}).get("partners") or []}
            leaned |= {r["marker"] for r in other.get("reference_gates") or []}
            leaned |= {c["marker"] for c in (other.get("carriers") or {}).get("chosen") or []}
            if marker not in leaned:
                continue
            key = unit_key(other["project"], other["marker"])
            if other["state"] in ASKS and not (other.get("used") or {}).get("packets"):
                other.pop("reference_gates", None)
                self.propose(other, rescore=True)
                self.log(event="rescored", unit=key, because=f"{marker} failed")
            else:
                flagged = other.setdefault("stood_on_failed", [])
                if marker not in flagged:
                    flagged.append(marker)
                self.log(event="reference_failed", unit=key, reference=marker)

    def ledger_fingerprint(self, units) -> str:
        """The partner gates the units' packet stands on -- each unit's
        references as `references_ready` gives them now, and the gate a
        conditional unit is gated within -- as a short hash; "" when none. A
        change means the packet's numbers and pictures describe gates that
        no longer hold."""
        rows = []
        for unit in units:
            if unit.get("project") is None or unit.get("marker") is None:
                continue
            for ref in self._references(unit):
                rows.append([unit["project"], unit["marker"], ref["marker"], ref["relation"],
                             ref["gate"], ref["confidence"]])
            condition = unit.get("condition") or {}
            if condition.get("within"):
                rows.append([unit["project"], unit["marker"], "within", condition["within"],
                             condition.get("partner_gate")])
            for carrier in (unit.get("carriers") or {}).get("chosen") or ():
                rows.append([unit["project"], unit["marker"], "carrier", carrier["marker"],
                             carrier["low"], carrier.get("high")])
        if not rows:
            return ""
        blob = json.dumps(rows, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]

    # -- readiness: several packets out at once --

    def _links(self, project):
        """{marker: markers whose gate it could read, or that could read
        its}: every relation the panel's tree gives it, stated or derived,
        either way round, among this session's markers of `project` -- what
        its scored start reads (`scoring.evidence_partners`, low-confidence
        exclusions included), the references a look plots
        (`context.references_for`), the lineage check (`lineage_purity`,
        every exclusion) and a parent's children. A marker waits for each of
        them that comes earlier in gating order, as the serial order has
        them decided when it reaches the marker, so a look out beside others
        stands on the same gates it would one at a time."""
        from plexora.plugins.gating.server.autogate import context

        from plexora.plugins.gating.server.autogate import hierarchy

        panel = self.panel_for(project)
        entries = panel.get("entries") or {}
        markers = {u["marker"] for u in self.units_of(project)}
        links = {m: set() for m in markers}
        for marker in markers:
            for rel in hierarchy.relations(panel, marker):
                ref = rel["marker"]
                if ref in markers and ref != marker:
                    links[marker].add(ref)
                    links[ref].add(marker)
            for partner in (entries.get(marker) or {}).get("partners") or []:
                ref = partner.get("marker")
                if ref not in markers or ref == marker:
                    continue
                # A planner's tiles-only proposal never makes a look wait.
                if context.CONFIDENCE_RANK.get(partner.get("confidence"), 0) < 1 \
                        or partner.get("proposed"):
                    continue
                if (entries.get(ref) or {}).get("role") in ("state", "signalling"):
                    continue
                links[marker].add(ref)
                links[ref].add(marker)
            # A state marker's carriers (`context.carriers_for`): its start and
            # its looks are drawn from their positives, so it waits for them.
            for carrier in context.carriers_for(panel, marker):
                ref = carrier["marker"]
                if ref in markers and ref != marker:
                    links[marker].add(ref)
                    links[ref].add(marker)
            # The exclusions the tree derives (a subset inherits its parents':
            # CD20 within CD45 excludes what CD45 excludes): the lineage check
            # needs those partners' gates, so a look waits for them too
            # (`lineage_screen`).
            for rel in hierarchy.relations(panel, marker):
                ref = rel["marker"]
                if rel["relation"] != "exclusive" or not rel["derived"] or ref not in markers \
                        or context.CONFIDENCE_RANK.get(rel["confidence"], 0) < 1 \
                        or (entries.get(ref) or {}).get("role") in ("state", "signalling"):
                    continue
                links[marker].add(ref)
                links[ref].add(marker)
        return links

    def depends_on(self, unit, links=None):
        """The units `unit` waits for before a look of it may go out: its
        linked partners earlier in gating order (`_links`), and the partner a
        conditional unit is gated within. Later partners wait for it instead,
        so two packets out at once never stand on each other."""
        project = unit["project"]
        links = self._links(project) if links is None else links
        rank = {m: i for i, m in enumerate(self.record["order"])}
        mine = rank.get(unit["marker"], 0)
        wanted = {m for m in links.get(unit["marker"], ()) if rank.get(m, 0) < mine}
        within = (unit.get("condition") or {}).get("within")
        if within:
            wanted.add(within)
        return [self.record["units"][unit_key(project, m)] for m in sorted(wanted)
                if unit_key(project, m) in self.record["units"]]

    def useful_lanes(self) -> int:
        """How many readers the panel keeps busy: its markers per step of
        its longest chain of markers each waiting for the one before
        (`depends_on`), rounded up, on the reference image. Past that a
        reader mostly waits on another's answer: lsp11385's 16-marker bench
        panel as that image plans it (a chain of 7) gives 3, where 2, 3 and
        4 lanes measured -37, -42 and -43 %; a panel whose every marker
        reads the one before gives 1."""
        project = self.record.get("reference_image") or self.record["images"][0]
        links = self._links(project)
        depth = {}
        for marker in self.record["order"]:
            unit = self.record["units"].get(unit_key(project, marker))
            if unit is not None:
                depth[marker] = 1 + max((depth.get(other["marker"], 0)
                                         for other in self.depends_on(unit, links)), default=0)
        if not depth:
            return 1
        return -(-len(depth) // max(depth.values()))

    def _settled(self, unit, links):
        """Whether every unit `unit` depends on is where the serial order
        has it when it reaches `unit`: terminal, or one it passes by --
        held on a limit question, accepted at T1 and waiting for its audit
        strip (its gate is written, and is what a later marker leans on), or
        a parent set aside for its children (`defer_for_children`)."""
        return all(passed_by(other) for other in self.depends_on(unit, links))

    def unprofiled_partner(self, unit, links=None) -> bool:
        """Whether a marker whose gate `unit` could read (`_links`, either side
        of it in gating order) still waits for the bulk pass. Until each is
        profiled -- and accepted at T1 there, or not -- what `unit`'s start and
        references stand on would be however far the pass had got when it was
        asked, not the data: a marker is not decided before then, one at a
        time or beside others."""
        if self.record.get("state") != "bulk_running":
            return False
        project = unit["project"]
        links = self._links(project) if links is None else links
        units = self.record["units"]
        return any((units.get(unit_key(project, m)) or {}).get("state") == "pending"
                   for m in links.get(unit["marker"], ()))

    def ready_units(self):
        """(decisions, why): the decisions that may go out now beside the
        packets already out, in gating order, as [(kind, [units])] -- and,
        when that is empty, why: `busy` (what is left waits on an outstanding
        packet), `wait` (on the bulk pass), `wait_user`, or None (nothing
        left). The serial order's rules (`next_unit`) hold within it: set-up
        first, nothing past a unit the bulk pass has not reached, the image's
        strip before the next image."""
        record = self.record
        held = record["outstanding"]
        busy = {key for entry in held.values() for key in entry.get("units") or ()}
        if any(entry.get("kind") in self.EXCLUSIVE_KINDS for entry in held.values()):
            return [], "busy"
        display_due, display_waiting = self.display_due()
        for kind, pending in (
                ("expression_setup", (record.get("expression") or {}).get("status") == "pending"),
                ("pixel_setup", (record.get("pixel") or {}).get("status") == "pending"),
                ("marker_naming", bool(record.get("naming_pending"))),
                ("panel_context", bool(record.get("panel_pending"))),
                ("partner_review", bool(record.get("review_pending"))),
                ("display_setup", bool(display_due)),
                ("replan", self._replan_due())):
            if pending:
                return ([], "busy") if held else ([(kind, [])], None)
        from plexora.plugins.gating.server.autogate import groups

        groups.maintain(self)
        bulk_running = record.get("state") == "bulk_running"
        picks = []

        def blocked(why):
            if picks:
                return picks, None
            return [], "busy" if held else why

        for project in record["images"]:
            if project in display_waiting:
                # Its looks are drawn with the brightness its check settles.
                return blocked("wait")
            units = self.units_of(project)
            if project != record.get("reference_image") and any(
                    u["state"] == "transfer_pending" for u in units):
                from plexora.plugins.gating.server.autogate import transfer

                if not transfer.reference_done(self):
                    open_ref = any(u["state"] not in TERMINAL
                                   for u in self.units_of(record["reference_image"]))
                    return blocked("wait" if bulk_running or open_ref else None)
                transfer.decide_image(self, project)
            links = self._links(project)
            strip, due = [], False
            for unit in units:
                if unit["state"] in TERMINAL or self.key_of(unit) in busy:
                    continue
                if unit["state"] == "pending":
                    if bulk_running:
                        due = True
                        break
                    self.close(unit, "manual_review_recommended",
                               "the deterministic pass did not reach this marker",
                               unlooked="not_profiled")
                    continue
                if unit["state"] != "accepted_t1" and (
                        not self._settled(unit, links)
                        or self.unprofiled_partner(unit, links)):
                    continue
                kind = self._decision(unit)
                if kind:
                    picks.append((kind, [unit]))
                    continue
                if unit["state"] == "accepted_t1":
                    strip.append(unit)
                    if len(strip) >= ENGINE["strip_batch"]:
                        due = True
                        break
            if strip:
                # The strip goes out alone, once what is out is answered, and
                # before this image's later markers or the next image.
                if picks:
                    return picks, None
                return ([], "busy") if held else ([("t1_strip", self._one_reading(strip))], None)
            if due:
                return blocked("wait")
        if picks:
            return picks, None
        if held:
            return [], "busy"
        if self.waiting_for_user():
            return [], "wait_user"
        self.screen_flags()
        return [], None

    def screen_flags(self):
        """Engine v6: once every marker has closed, screen the panel and flag its suspects for review
        (`screen.start`); nothing is reopened. A screen that fails is logged and ends, never the session."""
        if not schemas.screen_engine(self.options["engine"]):
            return
        from plexora.plugins.gating.server.autogate import screen

        try:
            screen.start(self)
        except Exception as exc:
            self.log(event="screen_error", error=f"{type(exc).__name__}: {exc}"[:300])
            self.record["screen"] = {"version": screen.VERSION, "status": "done",
                                     "error": f"{type(exc).__name__}: {exc}"[:300]}

    # -- the contrast check (`display_setup`) --

    def display_due(self):
        """(due, waiting): images whose contrast check may go out now (their
        calibration is stored, or the bulk pass is not running to store it),
        and images whose check waits on the bulk pass's calibration. Both
        empty when the session does not check (`display.status` not pending)."""
        display = self.record.get("display") or {}
        if display.get("status") != "pending":
            return [], []
        projects = display.get("projects") or {}
        calibrated = self.record.get("calibration") or {}
        bulk_running = self.record.get("state") == "bulk_running"
        due, waiting = [], []
        for project in self.record["images"]:
            if (projects.get(project) or {}).get("status") != "pending":
                continue
            if project in calibrated or not bulk_running:
                due.append(project)
            else:
                waiting.append(project)
        return due, waiting

    def settle_display(self):
        """The check's overall status from its images': applied once none is
        pending (`unavailable` when every image was)."""
        display = self.record.get("display") or {}
        if display.get("status") != "pending":
            return
        states = [e.get("status") for e in (display.get("projects") or {}).values()]
        if "pending" in states:
            self.close_display_units()
            return
        display["status"] = "unavailable" if states and all(
            s == "unavailable" for s in states) else "applied"
        self.close_display_units()

    def close_display_units(self):
        """An auto-contrast run's markers (`purpose: contrast`) close
        `display_set` once their image's brightness is settled -- by the check,
        by the rule, or with no check possible: nothing else is decided for
        them. Nothing in a gating session."""
        if self.options["purpose"] != "contrast":
            return
        projects = (self.record.get("display") or {}).get("projects") or {}
        for project in self.record["images"]:
            entry = projects.get(project) or {}
            status = entry.get("status")
            if status in (None, "pending"):
                continue
            reason = (f"no contrast check: {entry.get('reason') or 'unavailable'}"
                      if status == "unavailable" else "brightness settled")
            for unit in self.units_of(project):
                if unit["state"] not in TERMINAL:
                    self.close(unit, "display_set", reason)

    def struck_out(self, packet):
        """A contrast check answered wrongly twice keeps the rule's windows
        and moves on (`transitions.strike_display`)."""
        if packet.get("kind") == "display_setup":
            from plexora.plugins.gating.server.autogate import transitions

            transitions.strike_display(self, packet)

    def _replan_due(self) -> bool:
        """Whether a `replan` packet waits to go out (`replan.pending`): not
        while the bulk pass runs -- a failure then is a profile's, and the
        markers it would reorder are not profiled yet."""
        from plexora.plugins.gating.server.autogate import replan

        return replan.pending(self.record) and replan.enabled(self) \
            and self.record.get("state") != "bulk_running"

    def next_ready(self, reader):
        """The next decision for `reader` beside the packets already out:
        the marker it answered last while that one still needs a look (its
        looks follow on, as in `next_unit`), else the first of
        `ready_units` -- of those, only what the reader is scoped to
        (`accepts`): a reader of other tasks never holds back this one's."""
        held = self.record["outstanding"]
        last = self.last_unit(reader)
        if last is not None and not any(e.get("kind") in self.EXCLUSIVE_KINDS
                                        for e in held.values()) \
                and self.key_of(last) not in {k for e in held.values() for k in e["units"]} \
                and (last["state"] in ASKS or last["state"] == "awaiting_regression") \
                and self._settled(last, self._links(last["project"])):
            kind = self._decision(last)
            if kind and self.accepts(kind, [last]):
                return kind, [last]
        picks, why = self.ready_units()
        mine = [pick for pick in picks if self.accepts(*pick)]
        if mine:
            return mine[0]
        if picks:
            # Ready, but all another task's: nothing for this reader now.
            return (None, []) if not held else ("busy", [])
        if why is None and not held:
            # Nothing ready and nothing out: the serial order decides (it
            # never waits on a unit no packet will settle).
            return self.next_unit()
        if why == "wait_user":
            return "wait_user", self.waiting_for_user()
        return why, []

    # -- choosing the next decision --

    def _decision(self, unit):
        """The packet kind a profiled, open unit needs now, or None when it
        settled, closed or waits on the audit sheet."""
        if self.check_user_edit(unit):
            return None
        if unit["state"] == "awaiting_regression":
            self.settle(unit)
        if unit["state"] in TERMINAL or unit["state"] not in ASKS:
            return None
        kind = ASKS[unit["state"]]
        # The absence check is a marker's first look when it has one: the same
        # scored start and wait for children come first. The lineage screen
        # waits for the cell look: whether any cell carries the stain comes
        # before whose cells the brightest are (LSP11761 PD1, absent to the
        # person, was closed for review by the screen and never shown).
        first = kind in ("t2_confirm", "absence_check", "cell_panel")
        if first and unit.get("scoring") is None:
            self.propose(unit)
        if kind == "t2_confirm" and schemas.panel_engine(self.options["engine"]):
            kind = self._to_panel(unit) or kind
        if kind in ("t2_confirm", "cell_panel"):
            self.lineage_screen(unit)
        if first and self.defer_for_children(unit):
            return None
        if kind == "t4_candidates" and not self.rounds_left(unit) \
                and not self.limit_reached(unit, "rounds"):
            return None
        if self.charges(kind, [unit]) and self.over_budget(unit) \
                and not self.limit_reached(unit, "budget"):
            return None
        return kind

    def next_unit(self):
        """(kind, [units]) of the next decision, or (None, [])."""
        record = self.record
        if (record.get("expression") or {}).get("status") == "pending":
            return "expression_setup", []
        if (record.get("pixel") or {}).get("status") == "pending":
            return "pixel_setup", []
        if record.get("naming_pending"):
            return "marker_naming", []
        if record.get("panel_pending"):
            return "panel_context", []
        if record.get("review_pending"):
            return "partner_review", []
        display_due, display_waiting = self.display_due()
        if display_due:
            return "display_setup", []
        if self._replan_due():
            return "replan", []
        from plexora.plugins.gating.server.autogate import groups

        groups.maintain(self)
        # Stay on the marker being refined: its next look follows its last,
        # so the evidence (and a mirrored viewer) does not jump between markers.
        last = self.last_unit()
        if last is not None and (last["state"] in ASKS
                                 or last["state"] == "awaiting_regression"):
            kind = self._decision(last)
            if kind:
                return kind, [last]
        bulk_running = record.get("state") == "bulk_running"
        for project in record["images"]:
            if project in display_waiting:
                return "wait", []
            units = self.units_of(project)
            if project != record.get("reference_image") and any(
                    u["state"] == "transfer_pending" for u in units):
                from plexora.plugins.gating.server.autogate import transfer

                if not transfer.reference_done(self):
                    return ("wait", []) if bulk_running or any(
                        u["state"] not in TERMINAL for u in self.units_of(
                            record["reference_image"])) else (None, [])
                transfer.decide_image(self, project)
            strip = []
            for unit in units:
                if unit["state"] in TERMINAL:
                    continue
                if unit["state"] == "pending":
                    # Gating order matters -- a later marker may need this one
                    # as its reference -- so nothing past a unit the bulk pass
                    # has not reached yet is asked about.
                    if bulk_running:
                        if strip:
                            return "t1_strip", self._one_reading(strip)
                        return "wait", []
                    self.close(unit, "manual_review_recommended",
                               "the deterministic pass did not reach this marker",
                               unlooked="not_profiled")
                    continue
                if bulk_running and unit["state"] != "accepted_t1" \
                        and self.unprofiled_partner(unit):
                    # Its partners' T1 gates are not all known yet: it waits,
                    # and nothing past it goes, as for a unit not reached.
                    if strip:
                        return "t1_strip", self._one_reading(strip)
                    return "wait", []
                kind = self._decision(unit)
                if kind:
                    return kind, [unit]
                if unit["state"] == "accepted_t1":
                    strip.append(unit)
                    if len(strip) >= ENGINE["strip_batch"]:
                        return "t1_strip", self._one_reading(strip)
            if strip:
                return "t1_strip", self._one_reading(strip)
        waiting = self.waiting_for_user()
        if waiting:
            return "wait_user", waiting
        if self.close_ungrouped():
            return self.next_unit()
        self.screen_flags()
        return None, []

    def close_ungrouped(self) -> bool:
        """Units still waiting for a group (engine v4) when nothing else is
        left to decide: True once something moved -- a marker grouped now
        that its last units were closed, a group carried -- else, the last
        resort, each closed for review rather than left open forever."""
        from plexora.plugins.gating.server.autogate import groups

        stuck = [u for u in self.record["units"].values() if u["state"] == "group_pending"]
        if not stuck or self.record.get("state") == "bulk_running":
            return False
        groups.maintain(self)
        if any(u["state"] != "group_pending" for u in stuck):
            return True
        for unit in stuck:
            self.close(unit, "manual_review_recommended",
                       "its group never reached a decision; written at its Auto gate for "
                       "review", unlooked="group_review")
        return True

    # -- packets (issue, replay, rerender: `BaseEngine`) --

    def progress(self):
        units = list(self.record["units"].values())
        done = sum(1 for u in units if u["state"] in TERMINAL)
        by_state = {}
        for unit in units:
            by_state[unit["state"]] = by_state.get(unit["state"], 0) + 1
        return {"units_done": done, "units_total": len(units), "by_state": by_state,
                "not_profiled": by_state.get("pending", 0),
                "waiting_for_user": [u["marker"] for u in self.waiting_for_user()],
                "images": len(self.record["images"]),
                # The bulk pass's last marker (`bulk._progress_announcer`):
                # what core's agent panel shows while the pass runs.
                "bulk": {"job_id": self.record.get("bulk_job_id"),
                         "state": self.record.get("state"),
                         **(self.record.get("bulk_progress") or {})},
                **({"dataset_progress": self.dataset_progress()}
                   if self.record.get("scope") == "dataset" else {})}

    def dataset_progress(self) -> dict:
        return dataset_progress(self.record)

    # -- questions for the user --

    def ask(self, unit, ask_user):
        """Store a question the data cannot settle; close the unit if the
        session asks users at all (max_tier 5)."""
        question = {"unit": unit_key(unit["project"], unit["marker"]),
                    "question": ask_user.question, "options": ask_user.options,
                    "why": ask_user.why, "asked_at": _now()}
        self.record.setdefault("questions", []).append(question)
        unit["question"] = question
        if int(self.options["max_tier"]) >= 5:
            self.close(unit, "insufficient_information", f"needs the user: {ask_user.question}",
                       unlooked="needs_user")
            return True
        return False


def observed_line(seen) -> str:
    """One line of what the contrast check saw of a marker (`Engine.
    observed_for`), for the report and the status."""
    parts = []
    if seen.get("pattern_seen"):
        location = seen.get("stain_location")
        parts.append(str(seen["pattern_seen"]).replace("_", " ")
                     + (f", {location.replace('_', ' ')}" if location else ""))
    if seen.get("n_dim"):
        parts.append(f"{len(seen['dim_stained'])} of {seen['n_dim']} dim cells stained")
    if seen.get("n_bright"):
        parts.append(f"{len(seen['artifacts'])} of {seen['n_bright']} brightest were debris")
    if seen.get("off_pattern"):
        parts.append("not the pattern its compartment has")
    return "; ".join(parts)


def dataset_progress(record) -> dict:
    """Where each image of a dataset session is, for the viewer's image
    switcher and the agent panel: `gating` while a look of it is out
    (`checking` when every one out is an audit sheet or a check),
    `profiling` while the bulk pass reads it, `done` / `review` once
    every marker closed, else `queued`; with the markers each counts."""
    looks = record.get("look_images") or {}
    out_now = {}
    for packet_id, entry in (record.get("outstanding") or {}).items():
        for key in entry.get("units") or ():
            unit = record["units"].get(key)
            if unit is None:
                continue
            slot = out_now.setdefault(looks.get(packet_id) or unit["project"],
                                      {"markers": [], "kinds": set()})
            if unit["marker"] not in slot["markers"]:
                slot["markers"].append(unit["marker"])
            slot["kinds"].add(entry.get("kind"))
    stages = record.get("bulk_images") or {}
    images = {}
    counts = {"images_active": 0, "images_total": len(record["images"]),
              "images_done": 0, "images_review": 0, "images_queued": 0,
              "markers_done": 0, "markers_total": 0}
    for project in record["images"]:
        units = [u for u in record["units"].values() if u.get("project") == project]
        done = sum(1 for u in units if u["state"] in TERMINAL)
        review = sum(1 for u in units if u["state"] in schemas.REVIEW_STATES
                     or u.get("needs_review"))
        slot = out_now.get(project)
        if slot:
            state = "checking" if slot["kinds"] <= CHECKING_KINDS else "gating"
        elif units and done == len(units):
            state = "review" if review else "done"
        elif stages.get(project) == "profiling":
            state = "profiling"
        else:
            state = "queued"
        images[project] = {"state": state, "markers_done": done,
                           "markers_total": len(units),
                           "active_markers": list(slot["markers"]) if slot else [],
                           "needs_review": review}
        counts["markers_done"] += done
        counts["markers_total"] += len(units)
        key = {"gating": "images_active", "checking": "images_active",
               "profiling": "images_active", "done": "images_done",
               "review": "images_review"}.get(state, "images_queued")
        counts[key] += 1
    return {"dataset": record.get("dataset"), "reference_image": record.get("reference_image"),
            "order": list(record["images"]), "images": images, "counts": counts}


def state_confidence(state):
    return {"technically_failed": "failed_qc", "no_positive_population": "low",
            "manual_review_recommended": "manual_review",
            "not_binary": "manual_review", "insufficient_information": "manual_review"}.get(
        state)


# -- what a viewer is told (pure: the Flask route uses these without an Engine) --


def phase_for(record, *, mirroring=False) -> str:
    """What the agent is doing, in `schemas.PHASES`: planning (set-up
    packets), inspecting (a look being shown in the viewer) or thinking (a look
    out for an answer), validating (a whole-image check), analyzing (the
    deterministic pass), summarizing (nothing left, or finished)."""
    if record.get("state") in schemas.FINISHED_STATES:
        return "summarizing"
    kind = record.get("outstanding_kind")
    if kind in schemas.SETUP_KINDS or kind in schemas.PLAN_KINDS or record.get("panel_pending") \
            or record.get("naming_pending") \
            or record.get("review_pending") or record.get("state") == "needs_setup":
        return "planning"
    if kind in schemas.LOOK_KINDS:
        return "inspecting" if mirroring else "thinking"
    if kind in schemas.CHECK_KINDS:
        return "validating"
    units = list((record.get("units") or {}).values())
    if units and all(u.get("state") in TERMINAL for u in units):
        return "summarizing"
    return "analyzing"


def summary_of(record) -> dict:
    """The run in counts, every bucket named by a `schemas` tuple: what the
    viewer's completed state says."""
    units = list((record.get("units") or {}).values())
    by_state = {}
    for unit in units:
        by_state[unit.get("state")] = by_state.get(unit.get("state"), 0) + 1

    def count(states):
        return sum(by_state.get(s, 0) for s in states)

    empty = count(schemas.EMPTY_GATE_STATES)
    low = by_state.get("accepted_low_confidence", 0)
    review = count(schemas.REVIEW_STATES) - low - empty
    return {"units_total": len(units), "units_done": count(TERMINAL),
            "accepted": count(schemas.ACCEPTED_STATES), "accepted_low_confidence": low,
            # REVIEW_STATES holds not_binary and insufficient_information already.
            "review": review,
            "empty": empty, "failed": by_state.get("technically_failed", 0),
            "skipped": count(schemas.SKIPPED_STATES),
            "written": sum(1 for u in units if u.get("receipts")),
            "proposed": sum(1 for u in units if u.get("proposed") is not None
                            and u.get("state") not in schemas.WRITTEN_STATES),
            "questions": len(record.get("questions") or []),
            # Answers taken from an earlier run of the same agent on identical
            # evidence (`memo`), and markers given more looks than the default.
            "replayed": len(record.get("replayed") or []),
            "extended": sum(1 for u in units if u.get("extensions")),
            "by_state": by_state}


def _same_pair(a, b):
    if a is None or b is None:
        return False
    return all(x is not None and y is not None and abs(float(x) - float(y))
               <= 1e-9 * max(1.0, abs(float(x))) for x, y in zip(a, b))


def seeded_order(items, seed):
    """A permutation of `items` fixed by `seed` (positional-bias guard)."""
    items = list(items)
    random.Random(seed).shuffle(items)
    return items
