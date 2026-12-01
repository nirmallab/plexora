"""The QC session's state machine: every transition decided by code.

A session holds units of five types for its image:

- **channel**: one per image channel. The bulk pass scans it; the agent audits
  it on a sheet with the others (`channel_audit`); it closes clean, flagged or
  failed once its candidates are settled.
- **candidate**: one per region a detector proposed (or the agent pointed
  at). It waits for its channel's audit, then is confirmed (`artifact_confirm`,
  up to three looks), scoped across channels (`artifact_scope`), localised
  (`artifact_localize`, then `artifact_grid`) and decided: confirmed with an
  action (exclude, warn, noted), dismissed, or sent to manual review. First
  looks go up to `confirm_batch` to a packet (`_confirm_batch`).
- **check**: one per image check and channel (Blur QC per nuclear channel,
  the Registration Check per comparison, Segmentation QC once -- scored and
  closed in the bulk pass: its calls are per-cell flags, never a region).
  The bulk pass scores it; once the audit is done the agent judges places sampled
  across its score (`score_review`, up to `score_rounds` looks as the bar
  moves), and its regions are decided, confirmed or dropped
  (`transitions.apply_score_review`) -- before the detector candidates, so a
  check's region takes in the same place a detector also found.
- **final**: one review of the whole picture before the session closes.

    candidate: awaiting_audit -> awaiting_confirm -> [awaiting_scope]
               -> [awaiting_localize -> awaiting_grid] -> DECIDE
    terminal:  confirmed_exclude | confirmed_warn | confirmed_noted | dismissed |
               merged | manual_review_recommended | user_kept | skipped_locked

Deciding is strictness-free: the agent's judgment is stored, and the action is
`strictness.decide_artifact` of it under the session's preset -- so a later
preset change re-derives every action without asking again. Writes happen only
in `apply` mode, each one an ROI written through the ROI plugin as a child
receipt of the session's operation (`<op>.<nnn>`) with an undo hint.
"""

from __future__ import annotations

import numpy as np

from plexora.agent.errors import AgentError
from plexora.plugins.qc.server import plane as qc_plane
from plexora.agent.sessions import budget as budgets
from plexora.agent.sessions.engine import BaseEngine, EngineContext
from plexora.agent.sessions.store import SessionStore
from plexora.plugins.qc.server import candidates as cand
from plexora.plugins.qc.server import answers as answer_models
from plexora.plugins.qc.server import schemas, strictness
from plexora import _work

if _work.threaded():
    # Imported once, here, by the thread that loads QC: the modules that
    # use shapely import it lazily, and with a session's packets drawn on
    # several threads at once (`packets.prerender`) and its checks scored on
    # several more, two first imports met in shapely's circular one
    # ("partially initialized module 'shapely.geometry.base'"). The browser
    # build runs one thing at a time and keeps the import lazy.
    import shapely.geometry  # noqa: F401,E402
    import shapely.ops  # noqa: F401,E402

KIND = "qc"
TERMINAL = schemas.TERMINAL_STATES
ENGINE = schemas.ENGINE
ASKS = schemas.ASKS
BUDGETED_KINDS = schemas.BUDGETED_KINDS

#: Candidate states the engine asks about, in the order a unit passes them.
CANDIDATE_ASKS = ("awaiting_confirm", "awaiting_scope", "awaiting_localize", "awaiting_grid")
#: The order the image checks' score reviews are served in.
REVIEW_ORDER = ("registration", "blur", "artifacts")


def store() -> SessionStore:
    return SessionStore(KIND)


def unit_key(project, type_, id_):
    return f"{project}::{type_}::{id_}"


class engine_for(EngineContext):
    """`with engine_for(call, session_id) as engine:` -- locked, fresh, saved."""

    def default_store(self):
        return store()

    def make(self):
        return QCEngine(self.call, self.session_id, st=self.st)

    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            # After the session's lock is let go: the ROI panel is told once
            # for everything this block wrote, never once per region.
            engine = getattr(self, "engine", None)
            if engine is not None:
                engine.flush_roi_panel()


def memo_versions():
    from plexora.agent.evidence import calibration
    from plexora.plugins.qc.server import checks_bulk, detectors, score_fields, sheets

    return (schemas.SCAN_VERSION, schemas.CELLS_VERSION, calibration.VERSION,
            f"scale:{calibration.SCALE}", sheets.RENDERER,
            f"checks:{checks_bulk.VERSION}", f"score_fields:{score_fields.VERSION}",
            *sorted(f"{k}:{v}" for k, v in detectors.versions().items()))


class QCEngine(BaseEngine):
    TERMINAL = TERMINAL
    ASKS = ASKS
    BUDGETED_KINDS = BUDGETED_KINDS
    SETUP_KINDS = schemas.SETUP_KINDS
    INVALID_ANSWERS = ENGINE["invalid_answers"]
    ANSWER_CAPABILITY = "qc.answer"
    NEXT_CAPABILITY = "qc.next"
    UNIT_NOUN = "candidate"
    MODULE = "qc"
    UNIT_DEFAULT = schemas.QC_UNIT_DEFAULT

    def __init__(self, call, session_id, *, st=None):
        super().__init__(call, session_id, st=st or store())
        self._scans = {}
        self._reviewing = False
        #: project -> what changed ("create", "update", "delete") since the
        #: ROI panel was last told (`flush_roi_panel`).
        self._roi_changed = {}

    # -- the ROI panel --

    def roi_changed(self, project, what):
        """Note that this engine changed `project`'s regions; the panel is
        told once, when the engine's block ends (`engine_for`)."""
        prior = self._roi_changed.get(project)
        self._roi_changed[project] = what if prior in (None, what) else "update"

    def flush_roi_panel(self) -> int:
        """Tell each project's open ROI panel, once, that its regions
        changed. Returns how many were told."""
        from plexora.plugins.qc.server import roi_link

        pending, self._roi_changed = self._roi_changed, {}
        told = 0
        for project, what in pending.items():
            told += bool(roi_link.tell_roi_panel(self.call, project, what))
        return told

    def _write_child(self, project):
        """The child call a region write is receipted under: its receipt is
        not announced on its own (the ROI panel hears of the write once per
        answer, `flush_roi_panel`; the session's `answered` event follows)."""
        import dataclasses

        return dataclasses.replace(self._child(project), notify=None)

    # -- hooks --

    def option_defaults(self):
        from plexora.plugins.qc.capabilities_session import option_defaults

        return option_defaults()

    def unit_key_of(self, ref):
        return unit_key(ref["project"], ref["type"], ref["id"])

    def unit_ref(self, unit):
        return {"project": unit["project"], "type": unit["type"], "id": unit["id"]}

    def unit_label(self, unit):
        if unit["type"] == "candidate":
            return f"{unit.get('class_hint')} in {unit.get('channel')}"
        if unit["type"] == "check":
            return f"{unit.get('check')} check on {unit.get('channel') or 'the mask'}"
        return str(unit["id"])

    def ref_label(self, ref):
        return f"{ref['type']}:{ref['id']}"

    def builders(self):
        from plexora.plugins.qc.server import packets

        return packets.BUILDERS

    def transitions(self):
        from plexora.plugins.qc.server import transitions

        return transitions.APPLY

    def answer_type(self):
        return answer_models.Answer

    def schema_for(self, kind):
        return answer_models.schema_for(kind)

    def memo_key(self, packet, images):
        from plexora.agent.sessions import memo

        if packet.get("kind") == "visual_scan":
            # Never replayed: its answer closes a pass whose regions the
            # agent draws with its tools while the packet is out, so an
            # earlier `done` would end a pass before it began.
            return None
        if packet.get("kind") == "stain_check":
            # The second reader is shown exactly what the first was; its
            # answer is its own (`stain_read` in the key only, never in what
            # it is sent, which would say a first reading came before).
            from plexora.plugins.qc.server import stain

            return memo.key(packet, images, versions=(
                *memo_versions(), stain.RENDERER, f"stain_read:{packet.get('_stain_read', 1)}"))
        return memo.key(packet, images, versions=memo_versions())

    def task_of(self, kind, units):
        """A stain picture read again is the task of that reading,
        `qc.stain_reader_<n>` (`tasks.yaml`): a worker of its own on the
        stain reader's model, which never saw the first answer."""
        from plexora.ai import tasks

        if kind == "stain_check":
            read = max((int(u.get("stain_read") or 1) for u in units or ()), default=1)
            if read > 1:
                return tasks.task_for(self.MODULE, kind, check=f"reader_{read}")
            return tasks.task_for(self.MODULE, kind)
        return super().task_of(kind, units)

    def memo_get(self, project, key):
        from plexora.agent.sessions import memo

        if key is None:
            return None
        return memo.get(KIND, project, key, self.options["agent"])

    def memo_put(self, project, key, answer, **about):
        from plexora.agent.sessions import memo

        memo.put(KIND, project, key, self.options["agent"], answer, **about)

    def narrate(self, packet):
        from plexora.plugins.qc.server import packets

        return packets.narrate(packet)

    def lean(self, packet):
        from plexora.plugins.qc.server import packets

        return packets.lean(packet, self.options)

    def trim(self, packet):
        from plexora.plugins.qc.server import packets

        return packets.trim(packet)

    def limit_request(self, unit, why, granted):
        used = unit.get("used") or budgets.empty()
        words = schemas.CLASS_WORDS.get(unit.get("class_hint"), "region")
        return {"unit": self.key_of(unit), "candidate": unit.get("id"),
                "label": f"The {words} in {unit.get('channel') or 'this image'}",
                "project": unit["project"], "channel": unit.get("channel"),
                "class_hint": unit.get("class_hint"), "why": why,
                "words": schemas.LIMIT_WORDS.get(why, why),
                "looks": int(used.get("packets", 0)), "extension": granted + 1,
                "max_extensions": int(self.options["max_extensions"]), "announced": False}

    def close_at_limit(self, unit, why, because):
        unit.pop("limit_request", None)
        self.manual_review(unit, f"stopped at {schemas.LIMIT_WORDS.get(why, why)} before a "
                                 f"confident conclusion ({because}); a person should judge "
                                 "this region")

    # -- access --

    @property
    def project(self):
        return self.record["images"][0]

    def units_of(self, type_, project=None):
        project = project or self.project
        return [u for u in self.record["units"].values()
                if u["type"] == type_ and u["project"] == project]

    def channel_unit(self, name, project=None):
        return self.record["units"].get(unit_key(project or self.project, "channel", name))

    def channel_context(self, project=None) -> dict:
        """{channel_names, cycles} of the image, from its scan: what lets an
        ROI's notes name a finding's channels by token (`schemas.channel_token`).
        Empty when the scan is not available."""
        try:
            scan = self.scan(project)
        except Exception:  # noqa: BLE001 -- the notes then list the channels
            return {}
        return {"channel_names": [c["name"] for c in scan.channels],
                "cycles": (scan.meta.get("cycles") or {}).get("cycles") or []}

    def scan(self, project=None):
        from plexora.plugins.qc.server import scan as scanmod

        project = project or self.project
        if project in self._scans:
            return self._scans[project]
        entry = (self.record.get("scan") or {}).get(project) or {}
        found = scanmod._MEMORY.get((project, entry.get("fingerprint"))) \
            or scanmod.load(project, entry.get("fingerprint"))
        if found is None:
            raise AgentError("precondition_missing", "the session's scan is not available; "
                             "resume the bulk pass", detail={"project": project})
        self._scans[project] = found
        return found

    def mask_of(self, unit):
        return cand.decode_mask(unit["mask"])

    def pixel_for(self, project=None):
        from plexora.server.utils import pixel_scale

        return pixel_scale.pixel_size(self.call.session.project(project or self.project))

    def calibration(self, project=None):
        from plexora.agent.evidence import calibration

        project = project or self.project
        names = [c["name"] for c in self.scan(project).channels]
        try:
            return calibration.current(self.call.session, project, names)
        except AgentError:
            return None

    def table(self):
        table = self.record.get("strictness") or {}
        return strictness.thresholds(table.get("preset", "standard"), table.get("custom"))

    # -- closing --

    def close(self, unit, state, reason, **_kwargs):
        # A candidate the shared harness sends to review (evidence it could
        # not draw, answers it could not read) becomes a warning region like
        # any other: evidence never vanishes.
        if unit["type"] == "candidate" and state == "manual_review_recommended" \
                and not self._reviewing:
            self.manual_review(unit, reason)
            return
        unit["state"] = state
        unit["reason"] = reason
        unit.pop("limit_request", None)
        self.log(event="closed", unit=self.key_of(unit), state=state, reason=reason)
        if unit["type"] == "channel" and state in TERMINAL:
            # A channel closed without its audit (the sheet could not be
            # drawn, the answers not read): its candidates get a look each.
            for candidate in self.units_of("candidate", unit["project"]):
                if unit["id"] in cand.audit_channels(candidate) and \
                        candidate["state"] == "awaiting_audit":
                    candidate["state"] = "awaiting_confirm"
        if unit["type"] == "candidate" and state in ("dismissed", "merged") \
                and unit.get("roi_id"):
            # A region written before (and reopened by the final review) that
            # is no longer an artifact stops excluding: it is noted, not removed.
            unit["action"] = "ignore"
            self.write_candidate(unit, klass=unit.get("class") or unit.get("class_hint")
                                 or "other_technical", action="ignore")

    def manual_review(self, unit, reason):
        """Stopped short of a conclusion: a candidate becomes a warning region
        of class `uncertain_manual_review` (never an exclusion; only noted
        when it is a large share of the tissue, `strictness.manual_review_action`),
        so evidence never vanishes because a budget ran out."""
        if unit["type"] != "candidate":
            self.close(unit, "manual_review_recommended", reason)
            return
        decision = dict(unit.get("decision") or {})
        decision.update(manual_review=True, artifact_class="uncertain_manual_review")
        unit["decision"] = decision
        action = strictness.manual_review_action(unit.get("measurement"))["action"]
        unit["action"] = action
        self._reviewing = True
        try:
            self.close(unit, "manual_review_recommended", reason)
        finally:
            self._reviewing = False
        self.write_candidate(unit, klass="uncertain_manual_review", action=action)

    def check_user_edit(self, unit) -> bool:
        """True (and the unit closed) when the user took the region over."""
        if unit["state"] in TERMINAL:
            return False
        locked = self.store.control(self.id).get("locked_units") or []
        if self.key_of(unit) in locked or unit.get("id") in locked:
            self.close(unit, "user_kept", "taken over by the user in the viewer")
            return True
        return False

    # -- deciding a candidate --

    def decide(self, unit):
        """Put a confirmed candidate in its terminal state and write its ROI."""
        decision = unit.get("decision") or {}
        klass = decision.get("artifact_class") or unit.get("class_hint") or "other_technical"
        # A class is kept only when the evidence it needs exists (class_rules).
        from plexora.plugins.qc.server import class_rules

        record = self.call.session.project(unit["project"])
        klass, adjusted = class_rules.supported_class(
            klass, channels=unit.get("channels") or [],
            image_channels=[c.get("fullname") or c.get("name")
                            for c in record.image.real_channels],
            hint=unit.get("class_hint"))
        if adjusted:
            decision["class_adjusted"] = adjusted
        decision["artifact_class"] = klass
        unit["decision"] = decision
        unit["class"] = klass
        merged_into = self._merge_target(unit)
        if merged_into is not None:
            merged_into.setdefault("merged", []).append(unit["id"])
            merged_into["channels"] = list(dict.fromkeys(
                [*merged_into.get("channels", []), *unit.get("channels", [])]))
            self.close(unit, "merged", f"the same region as {merged_into['id']}")
            self.store_channels(merged_into)
            return
        # The pixels are traced before the action is derived: how much tissue
        # a region removes is the trace's area, not its envelope's.
        self.refine_unit(unit)
        unit.setdefault("measurement", {})["support"] = strictness.measured_support(unit)
        action = strictness.decide_artifact(decision, unit.get("measurement"),
                                            self.table())["action"]
        unit["action"] = action
        state = {"exclude": "confirmed_exclude", "warn": "confirmed_warn",
                 "ignore": "confirmed_noted"}[action]
        self.close(unit, state, f"confirmed {schemas.CLASS_WORDS.get(klass, klass)}; "
                                f"{action}")
        self.write_candidate(unit, klass=klass, action=action)

    def _explained_by(self, unit):
        """A confirmed region that explains this candidate before its first
        look, so no packet is spent on it; None otherwise. Either the same
        class over the same place -- any confirmed action, overlapping it by
        `explained_iou` (IoU): the same artifact seen twice -- or a region
        already excluded that it lies `merge_contain` inside, covering its
        channels (or every cell, a whole-cell class): its cells are excluded
        whatever the look would say. Both only from a region whose class
        explains a place no later than the candidate's would
        (`consolidate.rank`)."""
        from plexora.plugins.qc.server import consolidate

        mask = self.mask_of(unit)
        mine = mask.sum()
        if not mine:
            return None
        hint = unit.get("class_hint")
        own = consolidate.rank(hint)
        channels = set(unit.get("channels") or ())
        for other in self.units_of("candidate", unit["project"]):
            if other is unit or other["state"] not in schemas.CONFIRMED_STATES \
                    or other.get("channel_level"):
                continue
            klass = other.get("class") or other.get("class_hint")
            if consolidate.rank(klass) > own:
                continue
            theirs = self.mask_of(other)
            inter = np.logical_and(mask, theirs).sum()
            if klass == hint:
                union = np.logical_or(mask, theirs).sum()
                if union and inter / union >= ENGINE["explained_iou"]:
                    return other
            if other["state"] != "confirmed_exclude":
                continue
            if klass not in schemas.WHOLE_CELL_CLASSES \
                    and not channels <= set(other.get("channels") or ()):
                continue
            if inter / mine >= ENGINE["merge_contain"]:
                return other
        return None

    def _merge_target(self, unit):
        if unit.get("channel_level"):
            return None  # a verdict on a channel is never the same place as another
        mask = self.mask_of(unit)
        for other in self.units_of("candidate", unit["project"]):
            if other is unit or other["state"] not in schemas.CONFIRMED_STATES \
                    or other.get("channel_level"):
                continue
            if (other.get("class") or other.get("class_hint")) != \
                    (unit.get("decision") or {}).get("artifact_class"):
                continue
            theirs = self.mask_of(other)
            inter = np.logical_and(mask, theirs).sum()
            union = np.logical_or(mask, theirs).sum()
            mine = mask.sum()
            # The same artifact seen from another channel or detector: the
            # same place (IoU), or this one lying almost wholly inside the
            # one already written. Never the other way round: a whole fold
            # decided after a fragment of it found by another detector is
            # written, and the fragment is consolidated into it at the end
            # (`consolidate`) -- merged away, the fold's outline was lost.
            if union and (inter / union >= ENGINE["merge_iou"]
                          or (mine and inter / mine >= ENGINE["merge_contain"])):
                return other
        return None

    def envelope_of(self, unit):
        """(GeoJSON, map mask) of the outline the agent judged: the squares it
        named, else the variant it chose (standard unless it chose), else the
        candidate's cells with the variant's margin. Where to trace, and what
        is written when there is nothing to trace."""
        from plexora.plugins.qc.server import polygons

        scan = self.scan(unit["project"])
        mask = self.mask_of(unit)
        chosen = unit.get("variant") or "standard"
        dilate = {"tight": 0, "standard": 1, "generous": 2}.get(chosen)
        closing = 1 if chosen == "generous" else 0
        if unit.get("envelope_geometry"):
            geometry = unit["envelope_geometry"]
            return geometry, polygons.geometry_to_grid(geometry, scan.grid, touch=True)
        variants = unit.get("variants") or {}
        if chosen in variants:
            geometry = variants[chosen]["geometry"]
            if dilate is not None:
                return geometry, polygons._close(polygons._dilate(mask, dilate), closing)
            return geometry, polygons.geometry_to_grid(geometry, scan.grid, touch=True)
        grown = polygons._close(polygons._dilate(mask, 1 if dilate is None else dilate),
                                closing)
        return polygons.mask_to_geometry(grown, scan.grid), grown

    def refine_unit(self, unit):
        """Trace the artifact inside its envelope and make that the outline
        written (`unit["geometry"]`), with the trace's record in
        `unit["refinement"]`. Never raises: a trace that fails, or finds
        nothing the guards trust, leaves the envelope as the outline."""
        from plexora.plugins.qc.server import polygons, refine

        envelope, envelope_mask = self.envelope_of(unit)
        unit["envelope_geometry"] = envelope
        measurement = unit.setdefault("measurement", {})
        if envelope is None:
            return None
        if unit.get("trace") == "map" and unit.get("detector") == "registration" \
                and not unit.get("whole_tissue") and self.options.get("refine", True):
            traced = self._nuclei_outline(unit, envelope)
            if traced is not None:
                return traced
        if unit.get("trace") == "object" and self.options.get("refine", True):
            traced = self._object_outline(unit, envelope, envelope_mask)
            if traced is not None:
                return traced
        if unit.get("trace") in ("map", "none", "object"):
            return self._map_outline(unit, envelope)
        margin = self.options.get("refine_margin_um")
        scan = self.scan(unit["project"])
        from plexora.plugins.qc.server import refine_sam

        key = [scan.meta.get("fingerprint"), polygons.geometry_hash(envelope),
               refine.VERSION, margin, (unit.get("decision") or {}).get("artifact_class")]
        # The segmentation model, when it can trace: a key of its own, so a
        # session that gains (or loses) the model retraces.
        version = refine_sam.model_version()
        if version is not None:
            key.append(f"sam:{version}")
        held = unit.get("refinement") or {}
        if held.get("key") == key and unit.get("geometry"):
            return held
        if not self.options.get("refine", True):
            record = {"status": "not_applicable", "reason": "tracing is off for this session",
                      "method": None, "kept_fraction": 1.0}
            geometry = envelope
        else:
            try:
                geometry, record = self._trace(unit, envelope, envelope_mask, margin)
            except Exception as exc:  # noqa: BLE001 -- the envelope is always a safe outline
                self.log(event="refine_failed", unit=self.key_of(unit), error=str(exc))
                geometry = envelope
                record = {"status": "fallback", "reason": f"tracing failed: {exc}",
                          "method": refine.method_for(unit.get("class")), "kept_fraction": 1.0}
        record.update(key=key, margin_um=margin)
        unit["geometry"] = geometry
        unit["refinement"] = record
        tissue_px = float((scan.meta.get("tissue") or {}).get("area_px") or 0.0)
        fraction = measurement.get("tissue_fraction")
        if record.get("status") == "refined" and tissue_px > 0:
            measurement["refined_fraction"] = min(1.0, polygons.area_of(geometry) / tissue_px)
        else:
            measurement["refined_fraction"] = fraction
        return record

    def _nuclei_outline(self, unit, envelope):
        """A registration or one-cycle region outlined by the reference
        nuclei it holds (`nuclei_trace`); None keeps the map outline, with
        why noted on the unit."""
        from plexora.plugins.qc.server import nuclei_trace, polygons

        scan = self.scan(unit["project"])
        key = ["nuclei", nuclei_trace.VERSION, scan.meta.get("fingerprint"),
               polygons.geometry_hash(envelope)]
        held = unit.get("refinement") or {}
        if held.get("key") == key and unit.get("geometry"):
            return held
        pixel = self.pixel_for(unit["project"])
        try:
            from plexora.server.utils import source_image

            with qc_plane.reader(self.call.session.image_data(unit["project"])) \
                    as source:
                geometry, record = nuclei_trace.trace(
                    self.call.session, unit["project"], unit, envelope, scan, source,
                    pixel_um=float(pixel["value"]) if pixel else None)
        except Exception as exc:  # noqa: BLE001 -- the map outline is always safe
            self.log(event="nuclei_trace_failed", unit=self.key_of(unit), error=str(exc))
            unit["nuclei_trace"] = {"status": "fallback", "reason": f"failed: {exc}"}
            return None
        if geometry is None:
            unit["nuclei_trace"] = record
            return None
        record["key"] = key
        unit["geometry"] = geometry
        unit["refinement"] = record
        measurement = unit.setdefault("measurement", {})
        tissue_px = float((scan.meta.get("tissue") or {}).get("area_px") or 0.0)
        if tissue_px > 0:
            measurement["refined_fraction"] = min(1.0, polygons.area_of(geometry) / tissue_px)
        return record

    def _object_outline(self, unit, envelope, envelope_mask):
        """An Artifact Detector region outlined by the segmentation model,
        when it is there, traces the class, and its outline passes the guards
        (`refine_sam.refine_object`); None keeps the detector's own outline,
        with why noted on the unit."""
        from plexora.plugins.qc.server import polygons, refine_sam

        version = refine_sam.model_version()
        if version is None:
            return None
        scan = self.scan(unit["project"])
        key = ["object", f"sam:{version}", scan.meta.get("fingerprint"),
               polygons.geometry_hash(envelope),
               (unit.get("decision") or {}).get("artifact_class")]
        held = unit.get("refinement") or {}
        if held.get("key") == key and unit.get("geometry"):
            return held
        pixel = self.pixel_for(unit["project"])
        try:
            result = refine_sam.refine_object(
                unit, envelope_mask, scan, self.call.session.image_data(unit["project"]),
                outline=envelope, pixel_um=float(pixel["value"]) if pixel else None)
        except Exception as exc:  # noqa: BLE001 -- the detector's outline is always safe
            self.log(event="object_sam_failed", unit=self.key_of(unit), error=str(exc))
            unit["sam_trace"] = {"status": "failed", "reason": str(exc)[:200]}
            return None
        if result.method != "sam":
            unit["sam_trace"] = result.params.get("sam") or {
                "status": "not_applicable", "reason": "the model does not trace this class"}
            return None
        record = result.to_record()
        record["key"] = key
        unit["geometry"] = result.geometry
        unit["refinement"] = record
        measurement = unit.setdefault("measurement", {})
        tissue_px = float((scan.meta.get("tissue") or {}).get("area_px") or 0.0)
        if tissue_px > 0:
            measurement["refined_fraction"] = min(1.0, polygons.area_of(result.geometry)
                                                  / tissue_px)
        return record

    def _map_outline(self, unit, envelope):
        """A check region whose outline is its score map's (`map`: nothing
        in the pixels to trace -- a misregistration, a cluster of badly
        segmented cells) or the tissue (`none`: the whole tissue): written
        as it is, and said so."""
        from plexora.plugins.qc.server import polygons, refine

        measurement = unit.setdefault("measurement", {})
        klass = (unit.get("decision") or {}).get("artifact_class") or unit.get("class_hint")
        if unit.get("trace") == "none":
            record = {"status": "not_applicable", "method": None, "kept_fraction": 1.0,
                      "reason": "the whole tissue: its outline is the region"}
        elif unit.get("trace") == "object":
            from plexora.plugins.qc.capabilities_checks import OBJECT_REFINEMENT

            record = dict(OBJECT_REFINEMENT)
        else:
            record = {"status": "map", "method": refine.MAP_METHODS.get(klass, "score_map"),
                      "kept_fraction": 1.0, "refine_um": unit.get("cell_um"),
                      "reason": "the check's score map is the outline"}
        record["key"] = [unit.get("trace"), polygons.geometry_hash(envelope)]
        unit["geometry"] = envelope
        unit["refinement"] = record
        scan = self.scan(unit["project"])
        tissue_px = float((scan.meta.get("tissue") or {}).get("area_px") or 0.0)
        if unit.get("channel_level"):
            # A cycle out of register everywhere removes no tissue -- its
            # markers are unreliable in every cell (`cells.calls`) -- so, as
            # for a failed stain (`transitions._decide_channel_level`), the
            # share of the tissue never caps its action.
            measurement["refined_fraction"] = 0.0
        elif record["status"] in ("map", "detector") and tissue_px > 0:
            measurement["refined_fraction"] = min(1.0, polygons.area_of(envelope) / tissue_px)
        else:
            measurement["refined_fraction"] = measurement.get("tissue_fraction")
        return record

    def _trace(self, unit, envelope, envelope_mask, margin):
        """(geometry, record) of one trace: the localize packet's own trace
        when it was drawn for this envelope, else the pixels read now."""
        from plexora.plugins.qc.server import polygons

        held = unit.get("localize_trace") or {}
        if held.get("geometry") and held.get("status") == "refined" \
                and held.get("margin_um") == margin \
                and held.get("class") == (unit.get("decision") or {}).get("artifact_class"):
            clipped = polygons.clip_to(held["geometry"], envelope)
            if clipped is not None:
                record = {k: v for k, v in held.items() if k != "geometry"}
                area = polygons.area_of(clipped)
                envelope_area = polygons.area_of(envelope)
                record.update(clipped_from="bbox", area_px2=area, envelope_area_px2=envelope_area,
                              kept_fraction=area / envelope_area if envelope_area else 1.0)
                return clipped, record
        from plexora.plugins.qc.server import refine_sam

        scan = self.scan(unit["project"])
        pixel = self.pixel_for(unit["project"])
        options = {"margin_um": margin} if margin is not None else {}
        # Classical trace and (for a physical artifact, when the model is
        # there) the model's: read inside the reader lock, inferred outside.
        result = refine_sam.trace(unit, envelope_mask, scan,
                                  self.call.session.image_data(unit["project"]),
                                  pixel_um=float(pixel["value"]) if pixel else None,
                                  envelope=envelope, options=options)
        if result.status != "refined":
            self.log(event="refine_fallback" if result.status == "fallback"
                     else "refine_skipped", unit=self.key_of(unit), reason=result.reason)
        return result.geometry or envelope, result.to_record()

    def write_candidate(self, unit, *, klass, action):
        """Write (apply mode) or propose the candidate's ROI; records it in
        the session's result either way."""
        from plexora.agent.receipts import make_receipt
        from plexora.plugins.qc.server import results, roi_link

        geometry = unit.get("geometry")
        if not geometry:
            geometry, _mask = self.envelope_of(unit)
        unit.setdefault("envelope_geometry", geometry)
        if geometry is None:
            unit["write_error"] = "no geometry"
            return None
        record = self._candidate_record(unit, klass=klass, action=action, geometry=geometry)
        if unit.get("channel_level"):
            # A verdict on whole channels (a cycle out of register
            # everywhere): recorded, never drawn -- the cells read it from
            # the result (`cells.calls`). The unit keeps no outline, so no
            # later look (the final review) shows it as a region.
            record["channel_level"] = True
            self._store_candidate(record)
            return None
        unit["geometry"] = geometry
        if self.options["mode"] != "apply":
            unit["proposed"] = True
            self._store_candidate(record)
            return None
        ds = self.call.session.image_data(unit["project"])
        if unit.get("roi_id"):
            # Decided again (the final review reopened it): the region takes
            # the new action, class and outline -- unless the user has made
            # it theirs. Receipted and undoable like the first write.
            return self._rewrite_candidate(ds, unit, record, klass=klass, action=action)
        names = self.channel_context(unit["project"]) if record.get("findings") else {}
        try:
            before, after, summary = roi_link.create(ds, record, action=action,
                                                     session_id=self.id, **names)
        except Exception as exc:
            from plexora.plugins.roi.server.repository import ConflictError

            if isinstance(exc, ConflictError):
                # The panel saved meanwhile: read again and write once more.
                before, after, summary = roi_link.create(ds, record, action=action,
                                                         session_id=self.id, **names)
            else:
                unit["write_error"] = str(exc)
                self.log(event="write_failed", unit=self.key_of(unit), error=str(exc))
                return None
        child = self._write_child(unit["project"])
        receipt = make_receipt(
            child, changed=True, before=None, after={"roi_id": summary["id"],
                                                     "name": summary["name"]},
            revision_before=before, revision_after=after, persistent_state="plugin_store:roi",
            undo_hint={"tool": "delete_roi", "arguments": {
                "project": unit["project"], "roi_id": summary["id"], "confirm": True,
                "base_revision": after}},
            extra={"parent_operation_id": self.record["operation_id"], "qc_session": self.id,
                   "candidate_id": unit["id"], "artifact_class": klass, "action": action})
        unit["roi_id"] = summary["id"]
        unit["written"] = {"revision": after, "category_id": summary["category_id"]}
        unit.setdefault("receipts", []).append(receipt.operation_id)
        self.record.setdefault("receipts", []).append(receipt.operation_id)
        record["roi_id"] = summary["id"]
        self._store_candidate(record)
        self.roi_changed(unit["project"], "create")
        results.upsert_roi_meta(unit["project"], [roi_link.meta_row(
            record, summary, result={"result_id": self.record["result_id"]},
            session_id=self.id, action=action,
            strictness=(self.record.get("strictness") or {}).get("preset"),
            agent=self.options["agent"], operation_id=receipt.operation_id)])
        return receipt.operation_id

    def _rewrite_candidate(self, ds, unit, record, *, klass, action):
        """The update path of `write_candidate`: the region QC wrote before
        follows the new decision, with a receipt (before/after, an
        `update_roi` undo) appended exactly as a first write's is. Returns
        the receipt's operation id, or None when nothing changed."""
        from plexora.agent.receipts import make_receipt
        from plexora.plugins.qc.server import roi_link
        from plexora.plugins.roi.server.repository import ConflictError

        roi_id = unit["roi_id"]
        try:
            try:
                changed = roi_link.update(ds, roi_id, action, record)
            except ConflictError:
                # The panel saved meanwhile: read again and write once more.
                changed = roi_link.update(ds, roi_id, action, record)
        except Exception as exc:
            unit["write_error"] = str(exc)
            self.log(event="write_failed", unit=self.key_of(unit), error=str(exc))
            return None
        record["roi_id"] = roi_id
        if changed is None:
            self._store_candidate(record)
            return None
        before, after = changed["before"], changed["after"]
        self.roi_changed(unit["project"], "update")
        told = self.call.notify is not None  # told once, when the block ends
        undo, partial = roi_link.undo_arguments(unit["project"], before,
                                                changed["revision_after"],
                                                reshaped=changed["reshaped"])
        hint = {"tool": "update_roi", "arguments": undo}
        if partial:
            hint["partial"] = True

        def brief(summary):
            return {"roi_id": summary["id"], "name": summary["name"],
                    "category_id": summary.get("category_id"),
                    "category": summary.get("category")}

        receipt = make_receipt(
            self._write_child(unit["project"]), changed=True, before=brief(before),
            after=brief(after), revision_before=changed["revision_before"],
            revision_after=changed["revision_after"], persistent_state="plugin_store:roi",
            reversible=not partial, undo_hint=hint,
            extra={"parent_operation_id": self.record["operation_id"], "qc_session": self.id,
                   "candidate_id": unit["id"], "artifact_class": klass, "action": action,
                   "rewrite": True, "roi_panel_notified": bool(told)})
        unit["written"] = {"revision": changed["revision_after"],
                           "category_id": after.get("category_id")}
        unit.setdefault("receipts", []).append(receipt.operation_id)
        self.record.setdefault("receipts", []).append(receipt.operation_id)
        self._store_candidate(record)
        return receipt.operation_id

    def _candidate_record(self, unit, *, klass, action, geometry):
        from plexora.plugins.qc.server import results

        decision = unit.get("decision") or {}
        return {"id": unit["id"], "detector": unit.get("detector"),
                "detector_version": unit.get("detector_version"), "class": klass,
                "class_alternatives": list(unit.get("alternatives") or []),
                "scope": decision.get("scope") or unit.get("scope_hint"),
                "channels": list(unit.get("channels") or []),
                "cycles": list(unit.get("cycles") or []), "geometry": geometry,
                "envelope_geometry": unit.get("envelope_geometry") or geometry,
                "refinement": {k: v for k, v in (unit.get("refinement") or {}).items()
                               if k != "key"} or None,
                "primary_metric": unit.get("primary_metric") or "",
                "peak": unit.get("peak"),
                "variant_chosen": unit.get("variant") or "standard",
                "severity": unit.get("severity"), "score": unit.get("score"),
                "metrics": unit.get("metrics") or {},
                "measurement": unit.get("measurement") or {},
                "ai_decision": {k: decision.get(k) for k in (
                    "verdict", "artifact_class", "severity", "confidence", "boundary",
                    "scope", "exclude_recommended", "manual_review", "source", "reasoning")},
                "evidence_artifacts": list(unit.get("artifacts") or []),
                # The agent's own words on every look it took (one per answer,
                # at most 300 characters each): the hover card's
                # interpretation line and the export's `ai_notes`.
                "notes": list(dict.fromkeys(unit.get("notes") or [])),
                "origin": unit.get("origin") or "detector",
                **({"method": unit["method"], "view": unit.get("view"),
                    "overlaps": list(unit.get("overlaps") or [])}
                   if unit.get("method") else {}),
                **({"check_unit": unit.get("check_unit"), "fine_grid": True,
                    "trace": unit.get("trace"), "cell_um": unit.get("cell_um"),
                    "whole_tissue": bool(unit.get("whole_tissue"))}
                   if unit.get("origin") == "check" else {}),
                **({"findings": unit["findings"],
                    "consolidated_from": list(unit.get("consolidated_from") or [])}
                   if unit.get("findings") else {}),
                **({"channel_level": True} if unit.get("channel_level") else {}),
                "roi_id": unit.get("roi_id"), "action": action, "state": unit["state"],
                "created_by": "agent", "user_state": {}, "session_id": self.id,
                "created_at": results.now_iso()}

    def store_channels(self, unit):
        """A written region that took in another's channels (a merge, an
        absorb) keeps them in the stored result: the cells follow the stored
        record (`roi_link.membership_meta`), not the session's unit."""
        from plexora.plugins.qc.server import results

        project = self.project
        channels = list(unit.get("channels") or [])
        with results.lock(project):
            document = results.load(project)
            result = results.get_result(project, document, self.record["result_id"])
            stored = ((result or {}).get("candidates") or {}).get(unit["id"])
            if stored is None or list(stored.get("channels") or []) == channels:
                return
            stored["channels"] = channels
            results.put_result(document, result)
            results.save(project, document)

    def _store_candidate(self, record):
        from plexora.plugins.qc.server import results

        project = self.project
        with results.lock(project):
            document = results.load(project)
            result = results.get_result(project, document, self.record["result_id"])
            if result is None:
                result = results.new_result(project, session_id=self.id)
                result["result_id"] = self.record["result_id"]
            record["action_by_strictness"] = strictness.actions_by_preset(record)
            result.setdefault("candidates", {})[record["id"]] = record
            results.put_result(document, result)
            results.save(project, document)

    def remove_rois(self, units, *, reason):
        """Delete the ROIs QC wrote for `units`, one write per project
        (`service.delete_rois`), each receipted (its undo writes it back); a
        removed unit keeps its id as `was_roi_id`. Returns the units whose
        ROI was removed: one gone already, locked, or in a batch the store
        refused stands as written, and the failure is logged."""
        from plexora.agent.receipts import make_receipt
        from plexora.plugins.qc.server import results
        from plexora.plugins.roi.server import service
        from plexora.plugins.roi.server.repository import ConflictError

        by_project = {}
        for unit in units:
            if unit.get("roi_id"):
                by_project.setdefault(unit["project"], []).append(unit)
        removed = []
        for project, held in by_project.items():
            ds = self.call.session.image_data(project)
            ids = [unit["roi_id"] for unit in held]
            try:
                try:
                    before, after, deleted = service.delete_rois(ds, ids)
                except ConflictError:
                    before, after, deleted = service.delete_rois(ds, ids)
            except Exception as exc:  # noqa: BLE001 -- regions left standing are still correct
                self.log(event="remove_failed", units=[self.key_of(u) for u in held],
                         error=str(exc))
                continue
            child = self._write_child(project)
            for unit in held:
                roi_id = unit["roi_id"]
                gone = deleted.get(roi_id)
                if gone is None:
                    self.log(event="remove_failed", unit=self.key_of(unit),
                             error=f"ROI {roi_id} is gone or locked")
                    continue
                receipt = make_receipt(
                    child, changed=True,
                    before={"roi_id": roi_id, "name": gone.get("name")},
                    after=None, revision_before=before, revision_after=after,
                    persistent_state="plugin_store:roi", reversible=False,
                    undo_hint={"tool": "create_roi", "arguments": {
                        "project": project, "category": gone.get("category"),
                        "geometry": gone.get("geometry"), "name": gone.get("name"),
                        "notes": gone.get("notes"), "base_revision": after}},
                    extra={"parent_operation_id": self.record["operation_id"],
                           "qc_session": self.id, "candidate_id": unit["id"],
                           "removed": reason})
                unit["was_roi_id"] = roi_id
                unit.pop("roi_id", None)
                unit.setdefault("receipts", []).append(receipt.operation_id)
                self.record.setdefault("receipts", []).append(receipt.operation_id)
                removed.append(unit)
            if deleted:
                results.drop_roi_meta(project, list(deleted))
                self.roi_changed(project, "delete")
        return removed

    def restore_records(self, updates):
        """Update the result's records of units whose ROIs moved elsewhere,
        in one write: `updates` is [(unit, fields)]; `roi_id` follows each
        unit and its `fields` are added."""
        from plexora.plugins.qc.server import results

        project = self.project
        with results.lock(project):
            document = results.load(project)
            result = results.get_result(project, document, self.record["result_id"])
            candidates = (result or {}).get("candidates") or {}
            changed = False
            for unit, fields in updates:
                record = candidates.get(unit["id"])
                if record is None:
                    continue
                record["roi_id"] = unit.get("roi_id")
                if unit.get("was_roi_id"):
                    record["was_roi_id"] = unit["was_roi_id"]
                record.update(fields)
                changed = True
            if changed:
                results.put_result(document, result)
                results.save(project, document)

    # -- settling ------------------------------------------------------------------

    def settle_channels(self):
        """Close every channel whose candidates are all settled, by the one
        rule a finished session's statuses follow (`finalize.channel_effects`):
        failed, flagged by a region scoped to it, else what its audit row
        said with nothing to outline (`audit_note`: a staining problem is
        settled on the row), else clean."""
        from plexora.plugins.qc.server import finalize

        checks = [u for u in self.units_of("check") if u["state"] not in TERMINAL]
        effects = None
        for channel in self.units_of("channel"):
            if channel["state"] != "awaiting_candidates":
                continue
            mine = [u for u in self.units_of("candidate")
                    if channel["id"] in cand.audit_channels(u)]
            if any(u["state"] not in TERMINAL for u in mine):
                continue
            # A channel an image check scores is settled once the check is.
            if any(channel["id"] in (c.get("channels") or [c.get("channel")]) for c in checks):
                continue
            if effects is None:
                effects = finalize.channel_effects(self)
            note = channel.get("audit_note") or {}
            if channel["id"] in effects["failed"]:
                self.close(channel, "failed_channel", "confirmed as a failed channel")
            elif channel["id"] in effects["affected"]:
                self.close(channel, "flagged", "a confirmed region is scoped to it")
            elif note.get("state") in ("flagged", "manual_review_recommended"):
                self.close(channel, note["state"], note.get("reason") or "the channel audit")
            else:
                self.close(channel, "clean", channel.get("reason") or "no artifact confirmed")

    # -- choosing the next decision ------------------------------------------------------

    def _candidate_kind(self, unit):
        if self.check_user_edit(unit):
            return None
        if unit["state"] not in CANDIDATE_ASKS:
            return None
        if unit.get("channel_level"):
            # A verdict on a channel is settled on its audit row, never
            # confirmed; one whose row was never audited is left for a person.
            self.manual_review(unit, "its channel was never audited: a person should "
                                     "look at the whole channel")
            return None
        if unit.get("held_for"):
            # A check's region waiting for its probes (check_candidates).
            from plexora.plugins.qc.server import check_candidates

            if check_candidates.still_held(self, unit) or unit["state"] not in CANDIDATE_ASKS:
                return None
        if self._batchable(unit) and unit.get("origin") != "check":
            explained = self._explained_by(unit)
            if explained is not None:
                explained.setdefault("merged", []).append(unit["id"])
                same = (explained.get("class") or explained.get("class_hint")) \
                    == unit.get("class_hint") and explained["state"] != "confirmed_exclude"
                self.close(unit, "merged", f"the same {unit.get('class_hint')} as "
                                           f"{explained['id']}, already confirmed" if same
                           else f"inside {explained['id']}, already excluded: its cells "
                                "are excluded whatever a look would say")
                return None
        kind = ASKS[unit["state"]]
        if not self.wants(unit, kind):
            return None
        return kind

    @staticmethod
    def _batchable(unit):
        """A first look at a candidate: batched with others on one sheet. A
        deeper look (`need_more_evidence`), or one the final review reopened,
        stays a packet of its own."""
        return unit["state"] == "awaiting_confirm" and not int(unit.get("level") or 0) \
            and not unit.get("reopened")

    def _confirm_batch(self, first, candidates=None):
        """`first` and up to `confirm_batch - 1` other first looks: the same
        class first, then the same channel, then in the session's order."""
        size = int(ENGINE["confirm_batch"])
        if size <= 1 or not self._batchable(first):
            return [first]
        if candidates is None:
            candidates = sorted(self.units_of("candidate", first["project"]),
                                key=lambda u: (-float(u.get("score") or 0), u["id"]))
        klass, channel = first.get("class_hint"), first.get("channel")
        others = [u for u in candidates if u is not first and self._batchable(u)]
        others.sort(key=lambda u: (u.get("class_hint") != klass, u.get("channel") != channel))
        batch = [first]
        for unit in others:
            if len(batch) >= size:
                break
            if self._candidate_kind(unit) == "artifact_confirm":
                batch.append(unit)
        return batch

    def next_unit(self):
        record = self.record
        bulk_running = record.get("state") == "bulk_running"
        self.settle_channels()
        last = self.last_unit()
        if last is not None and last["type"] == "candidate" and last["state"] in CANDIDATE_ASKS:
            kind = self._candidate_kind(last)
            if kind:
                return kind, self._confirm_batch(last) if kind == "artifact_confirm" \
                    else [last]
        project = self.project
        channels = sorted(self.units_of("channel", project), key=lambda u: u["order"])
        batch = int(ENGINE["audit_batch"]) * int(ENGINE["audit_sheets_per_packet"])
        ready = [u for u in channels if u["state"] == "scanned"]
        waiting_scan = any(u["state"] == "pending" for u in channels)
        if ready:
            if len(ready) >= batch or not (bulk_running and waiting_scan):
                return "channel_audit", ready[:batch]
            return "wait", []
        if bulk_running and waiting_scan:
            return "wait", []
        order = {u["id"]: u["order"] for u in channels}
        # The image checks, before the detector candidates: a check's regions
        # are decided from one look at its score, and take in the detector
        # candidates at the same place. Registration first: a field out of
        # register explains its place before focus does (`consolidate.rank`).
        rank = {c: i for i, c in enumerate(REVIEW_ORDER)}
        for unit in sorted(self.units_of("check", project),
                           key=lambda u: (rank.get(u.get("check"), 9),
                                          order.get(u.get("channel"), 0), u["id"])):
            if unit["state"] == "awaiting_score_review" and not self.check_user_edit(unit) \
                    and self.wants(unit, "score_review"):
                return "score_review", [unit]
        # The visual pass, once every check is reviewed and before the
        # detector candidates: a region the agent outlines on the overview
        # explains the candidates inside it (`_explained_by`), so no look is
        # spent on them.
        for unit in self.units_of("check", project) if not self.region_checks_scoring() else ():
            if unit.get("check") == "visual" and unit["state"] == "awaiting_visual_scan":
                return "visual_scan", [unit]
        # Low quality staining: one picture per marker, in channel order; a
        # picture read as failed goes out again to a second, blind reader --
        # after every first reading, then every second before a third. Each
        # reading is a worker of its own: interleaved, a re-read started a
        # fresh worker for one packet after every failed stain
        # (lsp35766_p193_2, 2026-11-23: 1-3 packets per worker, quota 8).
        for unit in sorted((u for u in self.units_of("check", project)
                            if u.get("check") == "stain"
                            and u["state"] == "awaiting_stain_check"),
                           key=lambda u: (int(u.get("stain_read") or 1),
                                          order.get(u.get("channel"), 0), u["id"])):
            return "stain_check", [unit]
        candidates = sorted(self.units_of("candidate", project),
                            key=lambda u: (order.get(u.get("audit_channel"), 0),
                                           -float(u.get("score") or 0), u["id"]))
        for unit in candidates if not self.region_checks_scoring() else ():
            kind = self._candidate_kind(unit)
            if kind:
                return kind, self._confirm_batch(unit, candidates) \
                    if kind == "artifact_confirm" else [unit]
        self.settle_channels()
        if bulk_running:
            return "wait", []
        waiting = self.waiting_for_user()
        others_open = [u for u in record["units"].values()
                       if u["type"] != "final" and u["state"] not in TERMINAL]
        final = record["units"].get(unit_key(project, "final", "final"))
        if final is not None and final["state"] in ("pending", "awaiting_review") \
                and not others_open:
            final["state"] = "awaiting_review"
            return "final_qc_review", [final]
        if waiting:
            return "wait_user", waiting
        return None, []

    # -- several packets out at once (`issue(parallel=N)`, the harness's lanes) ---------

    def issue(self, unit=None, *, reader=None, parallel=None, tasks=None):
        """`BaseEngine.issue`, remembering the AI task of the packet each
        reader was given last: `next_ready` keeps a reader on its task while
        that task has work, so its worker's cached history stays useful."""
        packet, images, status = super().issue(unit, reader=reader, parallel=parallel, tasks=tasks)
        if status == "packet" and packet is not None and packet.get("task"):
            self.reader(reader)["task"] = packet["task"]
        return packet, images, status

    def _out_keys(self):
        """The unit keys of every packet out for an answer, and of every
        decision a reader is drawing outside the lock (`reserve`)."""
        return {k for entry in self.record["outstanding"].values() for k in entry.get("units") or ()} \
            | self.reserved_keys()

    @property
    def PREPARABLE(self):
        from plexora.plugins.qc.server import packets

        return packets.PREPARABLE

    def prerender(self, kind, units) -> int:
        from plexora.plugins.qc.server import packets

        return packets.prerender(self, kind, units)

    def outstanding_unit(self, unit) -> bool:
        """Whether a packet holding `unit` is out: its look is under way, so
        nothing closes it without that look (`transitions._absorb`,
        `check_candidates.settle_held`) -- in a serial run it would already
        have been decided by then."""
        return self.key_of(unit) in self._out_keys()

    def grid_box(self, unit):
        """[y0, x0, y1, x1) of a candidate's mask on the map grid, kept on the
        unit (`transitions` drops it when it redraws the mask). None for an
        empty mask."""
        box = unit.get("grid_box")
        if box is None and "grid_box" not in unit:
            mask = self.mask_of(unit)
            ys, xs = np.nonzero(mask)
            box = [int(ys.min()), int(xs.min()), int(ys.max()) + 1, int(xs.max()) + 1] \
                if ys.size else None
            unit["grid_box"] = box
        return box

    def touching(self, unit, others):
        """The candidates of `others` whose map box meets `unit`'s. Every way
        one candidate's decision changes another's -- `_explained_by`,
        `_merge_target`, `transitions._absorb`, a confirm packet's
        neighbours -- needs their masks to overlap, so candidates whose boxes
        do not meet are decided independently. A box is a superset of its
        mask: a pair that may interact is never missed."""
        mine = self.grid_box(unit)
        if mine is None:
            return []
        y0, x0, y1, x1 = mine
        out = []
        for other in others:
            if other is unit:
                continue
            box = self.grid_box(other)
            if box is not None and box[0] < y1 and y0 < box[2] and box[1] < x1 and x0 < box[3]:
                out.append(other)
        return out

    def ledger_fingerprint(self, units) -> str:
        """For a candidate packet issued beside others: the decided candidates
        it can interact with (`touching`) and how each was decided -- what
        `_merge_target`, `_explained_by` and `transitions._absorb` read.
        `next_ready` never lets another answer decide one while the packet is
        out, so this is a safety net: a change refuses the answer (`reissue`)
        rather than apply it beside decisions it was not built on. A candidate
        the bulk pass adds meanwhile is undecided, and is not part of it: a
        serial run applies its answer beside that one too."""
        import hashlib

        cands = [u for u in units if u.get("type") == "candidate"]
        if not cands:
            return ""
        others = self.units_of("candidate", cands[0]["project"])
        seen = {}
        for unit in cands:
            for other in self.touching(unit, others):
                if other in cands or other["state"] not in TERMINAL:
                    continue
                seen[other["id"]] = other["state"]
        if not seen:
            return ""
        text = ";".join(f"{k}={v}" for k, v in sorted(seen.items()))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    def _candidate_free(self, unit, ranked, out_keys, batch=()):
        """Whether `unit` may be looked at now beside the packets out: no
        candidate it touches is out, and none ranked before it is still to be
        decided -- except one held for its probes, which a serial run passes
        by too. Touching candidates are so decided in the serial order, and
        their decisions are the serial run's (conflict-serializable). A
        candidate in `batch` counts as decided with it (a serial batch puts
        touching first looks on one sheet)."""
        if self.key_of(unit) in out_keys:
            return False
        rank = ranked[unit["id"]]
        in_batch = {u["id"] for u in batch}
        for other in self.touching(unit, self._open_candidates):
            if other["id"] in in_batch or other["state"] in TERMINAL:
                continue
            if self.key_of(other) in out_keys:
                return False
            if ranked.get(other["id"], 1 << 30) < rank and not other.get("held_for") \
                    and not self._closes_unasked(other, out_keys):
                return False
        return True

    def _closes_unasked(self, unit, out_keys) -> bool:
        """Whether `unit` is settled without a look now (`_candidate_kind`:
        explained by a region already confirmed, a channel verdict left for a
        person, a user's edit) -- evaluated, as `next_unit` evaluates the
        candidates it passes, only when no candidate it touches is out: what
        settles it reads only decisions already made, which no pending answer
        can then change. A serial run would have settled it on its way to the
        candidates after it; here it no longer holds them back."""
        if unit["state"] not in CANDIDATE_ASKS:
            return unit["state"] in TERMINAL
        if any(self.key_of(o) in out_keys for o in self.touching(unit, self._open_candidates)):
            return False
        self._candidate_kind(unit)
        return unit["state"] in TERMINAL

    def region_checks_scoring(self) -> bool:
        """Whether the bulk pass is still running past its scan: scoring the
        image checks, or running the detectors a skipped check falls back to.
        The candidates and the visual pass wait for it. A check's region takes
        in the detector candidates at its place that no one has looked at
        (`transitions._absorb`), a fallback detector adds candidates beside
        the ones there, and a region's outline is traced from what the checks
        computed (`nuclei_trace`): a candidate decided before the pass ends is
        decided differently from one decided after, so the result would follow
        which finished first, the bulk pass or the looks. The channel audit,
        the score reviews and the stain checks go out meanwhile."""
        return self.record.get("state") == "bulk_running"

    def _check_phase_open(self, out_kinds, checks):
        """Whether a score review is still to come or out, or a check that
        writes regions is still scoring: the detector candidates and the
        visual pass wait for every one (`next_unit`)."""
        if "score_review" in out_kinds or self.region_checks_scoring():
            return True
        return any(u["state"] == "awaiting_score_review" and not self.check_user_edit(u)
                   for u in checks)

    def next_ready(self, reader):
        """The next decision for `reader` beside the packets already out, or
        `busy` when everything left waits on an answer. Nothing goes out that
        a pending answer could make unnecessary or change:

        - channel audit pages, score reviews and stain checks depend on no
          other answer (a score review reads only its own check's field, a
          stain verdict changes no channel, cell or gate), so any number go
          out side by side -- a stain re-read only after its unit's previous
          reading was answered, a second score round after the first;
        - the visual pass waits for every score review, as in `next_unit`,
          and goes out with nothing but stain checks beside it;
        - candidates wait for the score reviews and the visual pass, as in
          `next_unit`, and then go out side by side only where they do not
          touch (`_candidate_free`); a reader follows on its own candidate;
        - the final review waits for everything, and goes out alone.

        Among what is ready, the reader's own task first, so its rolling
        worker's cache is read rather than another written."""
        record = self.record
        # A decision another reader is drawing outside the lock (`reserve`)
        # counts as out, exactly as its packet will once built.
        held = {**record["outstanding"], **self.reservations()}
        out_kinds = {entry.get("kind") for entry in held.values()}
        if "final_qc_review" in out_kinds:
            return "busy", []
        out_keys = self._out_keys()
        project = self.project
        bulk_running = record.get("state") == "bulk_running"
        self.settle_channels()
        visual_out = "visual_scan" in out_kinds
        order = {u["id"]: u["order"] for u in self.units_of("channel", project)}
        checks = self.units_of("check", project)
        picks = []

        # The reader's own candidate, while it still needs a look: its
        # deeper looks follow on, as in `next_unit`.
        last = self.last_unit(reader)
        cands_ready = not visual_out and not self._check_phase_open(out_kinds, checks) \
            and not any(u.get("check") == "visual" and u["state"] == "awaiting_visual_scan"
                        for u in checks)
        candidates = sorted(self.units_of("candidate", project),
                            key=lambda u: (order.get(u.get("audit_channel"), 0),
                                           -float(u.get("score") or 0), u["id"]))
        ranked = {u["id"]: i for i, u in enumerate(candidates)}
        self._open_candidates = [u for u in candidates if u["state"] not in TERMINAL]
        if cands_ready and last is not None and last["type"] == "candidate" \
                and last["state"] in CANDIDATE_ASKS \
                and self._candidate_free(last, ranked, out_keys):
            kind = self._candidate_kind(last)
            if kind and self.accepts(kind, [last]):
                # As `next_unit`'s follow-on: the batch drawn in score order.
                by_score = sorted(candidates, key=lambda u: (-float(u.get("score") or 0), u["id"]))
                return kind, (self._free_batch(last, by_score, ranked, out_keys)
                              if kind == "artifact_confirm" else [last])

        if not visual_out:
            channels = sorted(self.units_of("channel", project), key=lambda u: u["order"])
            batch = int(ENGINE["audit_batch"]) * int(ENGINE["audit_sheets_per_packet"])
            ready = [u for u in channels if u["state"] == "scanned"]
            waiting_scan = any(u["state"] == "pending" for u in channels)
            if ready and (len(ready) >= batch or not (bulk_running and waiting_scan)):
                picks.append(("channel_audit", ready[:batch]))
            rank = {c: i for i, c in enumerate(REVIEW_ORDER)}
            for unit in sorted(checks, key=lambda u: (rank.get(u.get("check"), 9),
                                                      order.get(u.get("channel"), 0), u["id"])):
                if unit["state"] == "awaiting_score_review" and self.key_of(unit) not in out_keys \
                        and not self.check_user_edit(unit) and self.wants(unit, "score_review"):
                    picks.append(("score_review", [unit]))
            if not held or out_kinds <= {"stain_check"}:
                if not self._check_phase_open(out_kinds, checks):
                    for unit in checks:
                        if unit.get("check") == "visual" and unit["state"] == "awaiting_visual_scan" \
                                and self.key_of(unit) not in out_keys:
                            picks.append(("visual_scan", [unit]))
        for unit in sorted((u for u in checks if u.get("check") == "stain"
                            and u["state"] == "awaiting_stain_check"
                            and self.key_of(u) not in out_keys),
                           key=lambda u: (int(u.get("stain_read") or 1),
                                          order.get(u.get("channel"), 0), u["id"])):
            picks.append(("stain_check", [unit]))
        if cands_ready:
            for unit in candidates:
                if unit["state"] not in CANDIDATE_ASKS \
                        or not self._candidate_free(unit, ranked, out_keys):
                    continue
                kind = self._candidate_kind(unit)
                if kind:
                    picks.append((kind, self._free_batch(unit, candidates, ranked, out_keys)
                                  if kind == "artifact_confirm" else [unit]))
                    break        # one candidate packet per pick: the batch is drawn from it
        mine = [pick for pick in picks if self.accepts(*pick)]
        if mine:
            task = self.reader(reader).get("task")
            same = [pick for pick in mine if task and self.task_of(*pick) == task]
            return (same or mine)[0]
        if picks:
            return ("busy", []) if held else (None, [])
        if held:
            return "busy", []
        # Nothing out and nothing ready here: the serial order decides what
        # remains (the final review, a wait for the bulk pass or the user).
        return self.next_unit()

    def _free_batch(self, first, candidates, ranked, out_keys):
        """`_confirm_batch` from the candidates free to go beside the packets
        out: the same picks a serial batch makes, among those."""
        size = int(ENGINE["confirm_batch"])
        if size <= 1 or not self._batchable(first):
            return [first]
        klass, channel = first.get("class_hint"), first.get("channel")
        others = [u for u in candidates if u is not first and self._batchable(u)]
        others.sort(key=lambda u: (u.get("class_hint") != klass, u.get("channel") != channel))
        batch = [first]
        for unit in others:
            if len(batch) >= size:
                break
            if self._candidate_free(unit, ranked, out_keys, batch=batch) \
                    and self._candidate_kind(unit) == "artifact_confirm":
                batch.append(unit)
        return batch

    def progress(self):
        out = super().progress()
        counts = {}
        for unit in self.record["units"].values():
            bucket = counts.setdefault(unit["type"], {"done": 0, "total": 0})
            bucket["total"] += 1
            bucket["done"] += int(unit["state"] in TERMINAL)
        out["by_type"] = counts
        out["not_scanned"] = sum(1 for u in self.units_of("channel") if u["state"] == "pending")
        # The bulk pass's own stage (bulk.py's `_progress_announcer`, kept by
        # `bulk_stage` beside the record), folded in beside the job id and
        # state `BaseEngine.progress` already puts in `bulk` -- so a caller
        # who only reads `progress` still sees it. A record written by an
        # older build may still carry it itself.
        from plexora.plugins.qc.server import bulk_stage

        stage = bulk_stage.read(self.store, self.id) \
            if self.record.get("state") == "bulk_running" else None
        stage = stage or self.record.get("bulk_progress")
        if stage:
            out["bulk"] = {**out["bulk"], **stage}
        bulk_stage.remember(self.id, out, self.record.get("images"))
        return out


# -- what a viewer is told (pure: the route uses these without an engine) -------------


def phase_for(record, *, mirroring=False) -> str:
    """The viewer's phase. With several packets out it is read from all of
    them -- set-up first, then a look, then a check -- not from whichever went
    out last, so it does not flick between lanes."""
    if record.get("state") in schemas.FINISHED_STATES:
        return "summarizing"
    kinds = {entry.get("kind") for entry in (record.get("outstanding") or {}).values()}
    kinds.add(record.get("outstanding_kind"))
    if kinds & set(schemas.SETUP_KINDS):
        return "planning"
    if kinds & set(schemas.LOOK_KINDS):
        return "inspecting" if mirroring else "thinking"
    if kinds & set(schemas.CHECK_KINDS):
        return "validating"
    units = list((record.get("units") or {}).values())
    if units and all(u.get("state") in TERMINAL for u in units):
        return "summarizing"
    return "analyzing"


def summary_of(record) -> dict:
    units = list((record.get("units") or {}).values())
    by_state = {}
    for unit in units:
        by_state[unit.get("state")] = by_state.get(unit.get("state"), 0) + 1
    channels = [u for u in units if u.get("type") == "channel"]
    # A finding consolidated into a category ROI is counted once, as that ROI;
    # a verdict on a whole channel is no region at all.
    cands = [u for u in units if u.get("type") == "candidate"
             and not u.get("consolidated_into") and not u.get("channel_level")]
    return {"units_total": len(units), "units_done": sum(1 for u in units
                                                          if u.get("state") in TERMINAL),
            "channels": {s: sum(1 for u in channels if u.get("state") == s)
                         for s in ("clean", "flagged", "failed_channel",
                                   "manual_review_recommended") if any(
                u.get("state") == s for u in channels)},
            "regions": {"exclude": sum(1 for u in cands if u.get("state") == "confirmed_exclude"),
                        "warn": sum(1 for u in cands if u.get("state") in (
                            "confirmed_warn", "manual_review_recommended")),
                        "noted": sum(1 for u in cands if u.get("state") == "confirmed_noted"),
                        "dismissed": sum(1 for u in cands if u.get("state") == "dismissed")},
            "written": sum(1 for u in cands if u.get("roi_id")),
            "text": _summary_text(channels, cands, record.get("planning_notes")),
            "planning_notes": list(record.get("planning_notes") or []),
            "proposed": sum(1 for u in cands if u.get("proposed")),
            "replayed": len(record.get("replayed") or []),
            "by_state": by_state}


def _summary_text(channels, cands, notes=None):
    """The panel's one line for a finished QC session, naming any check that
    was not run (`planning_notes`): silence on a check is not a clean result."""
    parts = []
    if channels:
        clean = sum(1 for u in channels if u.get("state") == "clean")
        parts.append(f"{len(channels)} channels ({clean} clean)")
    excluded = sum(1 for u in cands if u.get("state") == "confirmed_exclude")
    warned = sum(1 for u in cands if u.get("state") in ("confirmed_warn",
                                                         "manual_review_recommended"))
    if excluded:
        parts.append(f"{excluded} region{'s' if excluded != 1 else ''} excluded")
    if warned:
        parts.append(f"{warned} flagged for a look")
    if not excluded and not warned:
        parts.append("no artifact confirmed")
    not_run = [n["check"] for n in notes or () if n.get("status") == "not_run"]
    if not_run:
        parts.append(f"not checked: {', '.join(not_run)}")
    return " · ".join(parts)
