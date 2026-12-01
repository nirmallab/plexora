"""The QC session as tools: start it, fetch a decision, answer it, finish.

    qc_session_start  -> {session_id, job_id}   (the scan and detectors run as a job)
    qc_next           -> one decision packet (+ <= 2 images), or a status
    qc_answer         -> the outcome, and the next packet inline
    qc_session_status -> the open units by state and why, the checks; `detail: full`
                         every unit's fields, the budget; `guide` the reading guide
    qc_session_finish -> close | commit (propose mode) | cancel | rollback
    qc_report         -> the HTML / PDF report of a session's result

The loop an agent runs is `qc_next`, then `qc_answer` until the answer says
`decided`. Packets are self-contained, so a new conversation can pick a
session up with `qc_next(session_id)`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from plexora import _work
from plexora.agent.errors import AgentError
from plexora.agent.receipts import make_receipt
from plexora.agent.registry import Capability, tool_name_of
from plexora.agent.schemas import AgentModel
from plexora.agent.sessions import budget as budgets
from plexora.agent.sessions import mirror as mirroring
from plexora.agent.sessions import tools as session_tools
from plexora.plugins.qc.server import schemas

OWNER = "qc"
TAGS = ("qc", "quality", "artifact", "fold", "focus", "session", "workflow", "exclude",
        "control")
STATE = "plugin_store:qc"
#: Residual rows (found but not pursued) a brief status/finish shows before
#: the rest are folded into `residual_totals` -- a session can hold ~90.
MAX_RESIDUAL_ROWS = 20


def _allowance(key, description):
    low, high = budgets.UNIT_BOUNDS[key]
    return Field(schemas.QC_UNIT_DEFAULT[key], ge=low, le=high, description=description)


class QCBudget(AgentModel):
    packets: int | None = _allowance("packets", "Looks per candidate (confirm, localise, "
                                                "grid); the audit and scope are free.")
    images: int | None = _allowance("images", "Images per candidate, over its looks.")
    pixels: int | None = _allowance("pixels", "Image pixels per candidate, over its looks.")
    chars: int | None = _allowance("chars", "Packet JSON characters per candidate.")


def _limit_default(name):
    return session_tools.limit_default(schemas.LIMIT_ENV, schemas.LIMIT_DEFAULTS,
                                       schemas.LIMIT_POLICIES, name)


def _refine_default() -> bool:
    import os

    value = os.environ.get(schemas.REFINE_ENV, "").strip().lower()
    return value not in ("0", "false", "no", "off")


#: Which image checks a session runs, unless it says: "all", "none", or a
#: comma list of blur, registration, segmentation, artifacts. "all" is every
#: check.
CHECKS_ENV = "PLEXORA_QC_CHECKS"


def _check_default(name, default=True):
    import os

    value = os.environ.get(CHECKS_ENV, "all").strip().lower()
    if value in ("", "all", "1", "true", "on"):
        return default
    if value in ("none", "0", "false", "off"):
        return False
    return name in {v.strip() for v in value.split(",")}


class QCChecks(AgentModel):
    """The image checks a session runs first: each scores the tissue, you
    judge places sampled across the score (`score_review`). One that cannot
    run here is skipped and says why."""

    # What you confirm becomes snug regions and cell calls. Each check
    # supersedes a scan detector: blur the focus one, registration the
    # registration one, artifacts the saturation one.
    #: The nuclear channels, or every channel when none is recognisable by name.
    blur: bool = Field(default_factory=lambda: _check_default("blur"),
                       description="Blur QC on the nuclear channels.")
    #: Not run, and said so in the report, when fewer than two DNA channels
    #: are recognisable by name.
    registration: bool = Field(default_factory=lambda: _check_default("registration"),
                               description="Registration Check of every nuclear channel "
                                           "against the reference.")
    #: Under/over-segmentation is reported, not outlined.
    segmentation: bool = Field(default_factory=lambda: _check_default("segmentation"),
                               description="Segmentation QC, when the project has a mask: "
                                           "where too large, too small and irregular cells "
                                           "cluster.")
    artifacts: bool = Field(default_factory=lambda: _check_default("artifacts"),
                            description="The Artifact Detector: folds, tears, debris and "
                                        "saturation, one review per category.")
    #: Four views: the brightest DNA across cycles, first against last
    #: cycle, the mean of the channels, where channels agree. Needs magic
    #: select; skipped and said so otherwise.
    visual: bool = Field(default_factory=lambda: _check_default("visual"),
                         description="After the checks, one look at the whole tissue on which "
                                     "you outline large artifacts the detectors missed "
                                     "(segment_qc_roi).")
    #: One picture per marker channel (`server/stain.py`): real, weak or
    #: failed. A flag for a person -- it never fails a channel or its cells.
    stain: bool = Field(default_factory=lambda: _check_default("stain"),
                        description="Low quality staining: one picture per marker channel, "
                                    "judged real, weak or failed (a first `failed` read again "
                                    "by a second, blind reader, a third when they differ). "
                                    "Flags only.")
    blur_channels: list[str] | None = Field(
        None, description="The channels Blur QC scores (default: the session's nuclear "
                          "channels, else every channel).")
    max_pixels: int | None = Field(
        None, ge=1_000_000, description="Skip Segmentation QC on an image of more "
                                        "full-resolution pixels than this.")


class QCBiology(AgentModel):
    """The sample's tissue and disease in the user's words: shown to every
    stain reading, which judges a marker against where it should be. Gating
    takes the same words (`gating_session_start`'s `biology`)."""
    tissue: str | None = Field(None, max_length=120, description="'colon', 'lymph node'.")
    disease: str | None = Field(None, max_length=120, description="'colorectal cancer'.")
    notes: str | None = Field(None, max_length=400)


class QCSessionOptions(AgentModel):
    scope: Literal["project"] = Field("project", description="One image (a dataset scope "
                                      "comes later).")
    project: str
    channels: list[str] | None = Field(None, description="Default: every channel of the image.")
    mode: Literal["apply", "propose"] = Field(
        "apply", description="apply: confirmed regions are written as ROIs as they are "
                             "decided (each receipted and undoable); propose: nothing is "
                             "written until qc_session_finish(action=commit).")
    strictness: Literal["lenient", "standard", "strict", "custom"] = Field(
        "standard", description="How readily a confirmed artifact excludes cells. Changing "
                                "it later re-derives every call without asking again.")
    custom_thresholds: dict[str, float] | None = Field(
        None, description="With strictness=custom: keys of the strictness table, each "
                          "within the lenient..strict band.")
    detectors: list[str] | None = Field(None, description="Default: every detector.")
    map_cell_um: float | None = Field(None, ge=5.0, le=500.0,
                                      description="The scan's map cell, microns a side "
                                                  "(default 50).")
    #: null: the tab showing this image, else the only one; the start
    #: result's `mirror.reason` says why it is on or off.
    mirror: bool | None = Field(
        None, description="Show each decision in an open viewer too. null: on when one "
                          "Plexora tab can be driven; true: ask for it; false: never.")
    view_id: str | None = None
    mirror_delay_ms: int = Field(mirroring.DEFAULT_DELAY_MS, ge=0, le=5000)
    image_format: Literal["webp", "png"] = "webp"
    reading: Literal["once", "every_packet"] = Field(
        "once", description="once: the reading guide comes with the start (and the status, "
                            "asked); every_packet: each packet repeats the texts it needs.")
    known_guide: str | None = Field(None, description="The `guide_version` of a reading guide "
                                    "you hold: it is not sent again.")
    budget: QCBudget = Field(default_factory=QCBudget, description="What each candidate may "
                                                                   "spend.")
    agent: str = Field("agent", max_length=80, description="Who answers (your model's name); "
                       "earlier answers are reused only from the same agent.")
    reuse_answers: bool = Field(True, description="Answer a packet identical to one this agent "
                                "answered before with that answer, without asking.")
    #: Default from PLEXORA_QC_ON_LIMIT.
    on_limit: Literal[schemas.LIMIT_POLICIES] = Field(
        default_factory=lambda: _limit_default("on_limit"),
        description="A candidate out of looks while the evidence says go on: ask (the "
                    "user), extend, or stop (manual review).")
    max_extensions: int = Field(default_factory=lambda: _limit_default("max_extensions"),
                                ge=0, le=10)
    #: The outline is where to look; normal tissue inside it is kept. Default
    #: from PLEXORA_QC_REFINE (on).
    refine: bool = Field(
        default_factory=_refine_default,
        description="Write each confirmed artifact's own pixels traced inside the outline "
                    "you judged. false: the outline itself.")
    refine_margin_um: float | None = Field(
        None, ge=0.0, le=50.0, description="The margin grown round a traced artifact, "
                                           "microns (default: the class's own, 3-10).")
    #: Default from PLEXORA_QC_CHECKS (all).
    checks: QCChecks = Field(default_factory=QCChecks, description="The image checks run "
                             "first; you judge places sampled across their scores.")
    background_roi: bool = Field(
        True, description="Write the glass outside the feathered tissue as one \"QC: "
                          "Background\" ROI (apply mode). Its cells are noted `background`, "
                          "never excluded unless the user renames or approves it so.")
    biology: QCBiology | None = Field(None, description="The tissue and disease the user "
                                      "named, shown to the stain check: a prior, never a rule.")
    seed: int = 0
    #: Default: from the session's planned work (`lanes_for`), or PLEXORA_QC_LANES.
    lanes: int | None = Field(
        None, ge=1, le=session_tools.MAX_PARALLEL,
        description="How many packets a harness answering this session keeps out at once "
                    "(`qc_next(parallel=...)`). Decisions that depend on no answer still out "
                    "go side by side; the rest wait. 1: one at a time. Default: as many as "
                    "the image's independent looks can fill.")
    #: False for the in-app harness, whose workers answer packets and call no
    #: tool: the visual pass then asks for the places to be listed for a
    #: person rather than drawn (`packets.visual_scan`).
    agent_tools: bool = Field(
        True, description="Whether whoever answers can call Plexora's tools while a packet "
                          "is out (the visual pass draws its regions with them). False: the "
                          "visual pass lists what it sees for a person instead.")


#: The fewest and most lanes a session is answered with when the start does
#: not name a number. The most is the tools' cap (`MAX_PARALLEL`): past it a
#: device's calls would crowd the gateway's per-minute rate on the short
#: looks, which the harness paces anyway (`decision._Pace`).
MIN_LANES = 2
MAX_LANES = session_tools.MAX_PARALLEL
#: The most worker conversations a delegate block asks an agent to run at
#: once on one QC session: a client launches them together (one message),
#: and each re-reads the skill and the reading guide.
DELEGATE_LANES = 8
#: Score reviews a lane answers in the time one stain check takes: a review
#: is ~5 s, a stain check ~104 s (medians of the local trace), so one lane
#: covers several reviews while the stain checks run.
REVIEWS_PER_LANE = 4


def lanes_for(requested=None, units=None) -> int:
    """The lanes a session is answered with: the start's `lanes`, else
    PLEXORA_QC_LANES, else what its planned work can fill -- every stain
    check at once (each is independent, and ~104 s), a lane per
    `REVIEWS_PER_LANE` score reviews, one for the audit -- between
    `MIN_LANES` and `MAX_LANES`. A 40-channel image fills the cap; a
    five-channel one, about five. 1 where no thread can run them (the
    browser build). A lane with nothing ready sleeps until an answer wakes
    it, so one the work cannot fill costs nothing."""
    import os

    if not _work.threaded():
        return 1
    if requested:
        return max(1, min(MAX_LANES, int(requested)))
    if os.environ.get("PLEXORA_QC_LANES"):
        try:
            return max(1, min(MAX_LANES, int(os.environ["PLEXORA_QC_LANES"])))
        except ValueError:
            pass
    checks = [u for u in (units or {}).values() if u.get("type") == "check"]
    stains = sum(1 for u in checks if u.get("check") == "stain")
    reviews = sum(1 for u in checks if u.get("check") in ("blur", "registration", "artifacts"))
    wanted = stains + -(-reviews // REVIEWS_PER_LANE) + 1
    return max(MIN_LANES, min(MAX_LANES, wanted))


def option_defaults() -> dict:
    return QCSessionOptions.model_construct(project="").model_dump(mode="json")


def _guide(reading, known=None):
    from plexora.plugins.qc.server import packets

    if reading != "once":
        return {}
    version = packets.guide_version()
    if known == version:
        return {"guide_version": version, "reading_guide": "unchanged (you hold it)"}
    return {"guide_version": version, "reading_guide": packets.reading_guide(),
            "reading_note": "every packet's `evidence.guide` names the entries of this guide "
                            "it relies on, and `answer_schema.see` its answer schema"}


def session_uri(session_id):
    return f"plexora://qc/session/{session_id}"


def _now():
    from plexora.agent.audit import now_iso

    return now_iso()


def _announce(call, record, session_id, event, /, **payload):
    from plexora.plugins.qc.server import events

    images = record.get("images") if isinstance(record, dict) else [record]
    events.announce(call.notify, images, session_id, event, **payload)


LABELS = {"unit_noun": "item", "subject_noun": "image", "finish_tool": "qc_session_finish",
          "outcomes": {"clean": "clean", "flagged": "artifact found",
                       "failed_channel": "failed channel",
                       "confirmed_exclude": "region excluded", "confirmed_warn": "region warned",
                       "confirmed_noted": "region noted", "dismissed": "not an artifact",
                       "manual_review_recommended": "for manual review",
                       "user_kept": "kept by you", "reviewed": "reviewed"}}


def start(call, inp):
    from plexora.agent import registry
    from plexora.agent.sessions.store import new_session_id
    from plexora.plugins.qc.server import engine as engines
    from plexora.plugins.qc.server import results, strictness

    record_ = call.session.project(inp.project)
    if record_.image.is_blank:
        raise AgentError("unsupported_modality", "this sample has no image to check")
    try:
        registry.get("roi.create")
    except Exception:
        raise AgentError("capability_unavailable", "QC writes its regions as ROIs; the ROI "
                         "plugin is not available in this process") from None
    table = strictness.thresholds(inp.strictness, inp.custom_thresholds)
    channel_records = list(record_.image.real_channels)
    names = [c.get("fullname") or c.get("name") for c in channel_records]
    if inp.channels:
        unknown = [c for c in inp.channels if c not in names]
        if unknown:
            raise AgentError("invalid_input", f"not channels of this image: {unknown}",
                             detail={"channels": names[:100]})
        names = [n for n in names if n in inp.channels]
    if not names:
        raise AgentError("invalid_input", "no channels to check")
    session_id = new_session_id("qs")
    project = inp.project
    units = {}
    for order, name in enumerate(names):
        units[engines.unit_key(project, "channel", name)] = {
            "type": "channel", "project": project, "id": name, "order": order,
            "state": "pending"}
    units[engines.unit_key(project, "final", "final")] = {
        "type": "final", "project": project, "id": "final", "state": "pending"}
    has_table = bool(record_.has_table)
    planning_notes = []
    if has_table:
        # The regions come from the image, but a cell call read off a
        # centroid (a region over the pixel budget, a signal test's
        # neighbours) would land elsewhere: said where the report says what
        # was not checked (lsp35766_p193_2).
        from plexora.agent.evidence import alignment

        placed = alignment.check(call.session, project)
        if placed["status"] == "misaligned":
            planning_notes.append({"check": "table_alignment", "status": "misaligned",
                                   "reason": placed["message"]})
    for unit in plan_checks(call.session, record_, project, names, inp.checks,
                            notes=planning_notes,
                            overrides=_stain_overrides(call, project, inp.checks)):
        units[engines.unit_key(project, "check", unit["id"])] = unit
    result_id = results.new_result_id()
    options = inp.model_dump(mode="json")
    # How many packets a harness keeps out at once: what the planned work can
    # fill, kept with the options so a resume answers with the same.
    options["lanes"] = lanes_for(inp.lanes, units)
    if inp.map_cell_um:
        options["scan_params"] = {"cell_um": float(inp.map_cell_um)}
    # The user's cycle groups (`set_qc_cycles`) enter the scan's fingerprint.
    options["cycles_override"] = results.load(project).get("cycles_override")
    record = {
        "session_id": session_id, "kind": "qc", "created_at": _now(),
        "principal": getattr(call.policy, "principal", None) or "agent",
        "options": options, "scope": "project", "state": "created",
        "operation_id": call.operation_id, "images": [project], "order": names,
        "units": units, "result_id": result_id, "has_table": has_table,
        "strictness": {"preset": inp.strictness, "custom": inp.custom_thresholds,
                       "thresholds": table},
        "planning_notes": planning_notes,
        "used": budgets.empty(), "receipts": [], "packet_seq": 0, "write_seq": 0,
        "mirror": session_tools.mirror_at_start(call, inp.mirror, inp.view_id,
                                                "qc.session_status", project=inp.project),
    }
    with results.lock(project):
        document = results.load(project)
        result = results.new_result(project, session_id=session_id,
                                    strictness={"preset": inp.strictness,
                                                "thresholds": inp.custom_thresholds},
                                    agent={"id": inp.agent,
                                           "principal": record["principal"]})
        result["result_id"] = result_id
        result["origin"] = "session"
        results.put_result(document, result)
        results.save(project, document)
    st = engines.store()
    st.create(record)
    st.sweep()
    receipt = make_receipt(call, changed=False, before=None,
                           after={"session_id": session_id, "project": project,
                                  "channels": names, "result_id": result_id},
                           persistent_state=STATE, reversible=False,
                           extra={"qc_session": session_id, "note": "the session's writes are "
                                  "receipted as <operation_id>.<nnn>"})
    job = TOOLS.submit_bulk(call, session_id)
    with engines.engine_for(call, session_id) as engine:
        engine.record["bulk_job_id"] = job["job_id"]
        phase = engines.phase_for(engine.record)
        progress = engine.progress()
    _announce(call, record, session_id, "started", phase=phase, progress=progress,
              order=names, images=[project], mode=inp.mode,
              view_id=record["mirror"].get("view_id"),
              viewer_attached=session_tools.mirroring(record["mirror"]), labels=LABELS,
              job_id=job["job_id"])
    return {"session_id": session_id, "job_id": job["job_id"], "project": project,
            "channels": names, "n_units": len(units), "mode": inp.mode,
            "strictness": inp.strictness, "result_id": result_id,
            "checks": [u["id"] for u in units.values() if u["type"] == "check"],
            "planning_notes": planning_notes, "lanes": options["lanes"],
            "mirror": {k: record["mirror"].get(k) for k in ("status", "requested", "view_id",
                                                            "reason", "last_error", "hint")
                       if record["mirror"].get(k)},
            "receipt": receipt.model_dump(mode="json"), "resource": session_uri(session_id),
            **_guide(inp.reading, inp.known_guide),
            **TOOLS.delegate_block(record, session_id),
            "next": f"{tool_name_of('qc.next')}(session_id) -- the first packet (a channel "
                    "audit) comes once the scan is done; answer each with "
                    f"{tool_name_of('qc.answer')}"}


def registration_reference(project, record, names, nuclear):
    """The DNA channel every cycle is registered against: the one the masks
    were segmented from (Segmentation QC's DNA channel) -- a cell's markers
    are measured inside an outline drawn on it, so that is the frame a cycle
    is out of. Without one set, the Registration panel's reference, then the
    first nuclear channel."""
    from plexora.plugins.qc.server import registration
    from plexora.plugins.qc.server.segqc import run as segqc

    chosen = segqc.settings(project).get("dna_channel")
    if chosen in names:
        return chosen
    state = registration.resolve(registration.load_state(project),
                                 registration.channel_names(record))
    return state.get("reference") if state.get("reference") in names else nuclear[0]


def _stain_overrides(call, project, checks) -> dict:
    """The user's panel-context entries the stain check reads (`stain.user_overrides`)."""
    if not getattr(checks, "stain", False):
        return {}
    from plexora.plugins.qc.server import stain

    return stain.user_overrides(call, project)


def plan_checks(session, record, project, names, checks, *, notes=None, overrides=None) -> list:
    """The check units a session runs, read from the channel names alone (no
    pixel is read): Blur QC per nuclear channel (every channel when none is
    recognisable), the Registration Check of every nuclear channel against
    the reference, Segmentation QC once when there is a mask, the Artifact
    Detector per category. Each unit starts `pending`; the bulk pass scores
    it. A check widened or not run is said so in `notes`, which the report
    and the final review read: nothing is dropped silently."""
    from plexora.agent import presets

    checks = checks or QCChecks()
    notes = [] if notes is None else notes
    units = []

    def unit(check, key, **extra):
        return {"type": "check", "project": project, "id": f"{check}:{key}", "check": check,
                "state": "pending", "offset_steps": 0, "rounds": 0, **extra}

    nuclear = [n for n in presets.nuclear_channels(names)]
    if checks.blur:
        chosen = [c for c in (checks.blur_channels or nuclear) if c in names]
        if not chosen and not checks.blur_channels:
            chosen = list(names)
            notes.append({"check": "blur", "status": "widened",
                          "reason": "no DNA channel is recognisable by name, so Blur QC "
                                    "scored every channel",
                          "channels": list(names)})
        for name in chosen:
            units.append(unit("blur", name, channel=name, channels=[name]))
    if checks.registration:
        if len(nuclear) > 1:
            reference = registration_reference(project, record, names, nuclear)
            for name in (n for n in nuclear if n != reference):
                units.append(unit("registration", name, channel=name, reference=reference,
                                  channels=[reference, name]))
        else:
            notes.append({"check": "registration", "status": "not_run",
                          "reason": "cycles were not compared: "
                                    + ("only one DNA channel" if nuclear else "no DNA channel")
                                    + " is recognisable by name",
                          "channels": list(nuclear)})
    if checks.segmentation:
        if getattr(record.segmentation, "available", False):
            units.append(unit("segmentation", "calls", channel=None, channels=[],
                              max_pixels=checks.max_pixels))
        else:
            notes.append({"check": "segmentation", "status": "not_run",
                          "reason": "the project has no segmentation mask", "channels": []})
    if checks.artifacts:
        from plexora.plugins.qc.server import artifacts

        for category in artifacts.CATEGORIES:
            units.append(unit("artifacts", category, channel=None, channels=[],
                              category=category))
    if checks.visual:
        from plexora.plugins.qc.server import refine_sam

        if refine_sam.available():
            units.append(unit("visual", "scan", channel=None, channels=[], written=[]))
        else:
            notes.append({"check": "visual", "status": "not_run",
                          "reason": "magic select is not installed, so the agent cannot "
                                    "outline what it sees on the overview",
                          "channels": []})
    if checks.stain:
        from plexora.plugins.qc.server import stain

        if not nuclear:
            notes.append({"check": "stain", "status": "not_run",
                          "reason": "no DNA channel is recognisable by name, so the fields "
                                    "every stain picture shares cannot be chosen",
                          "channels": []})
        else:
            for name in stain.checked_channels(names, nuclear):
                try:
                    partner, words = stain.partner(names, name, exclude=nuclear,
                                                   overrides=overrides)
                except Exception:  # noqa: BLE001 -- a partner is a help, never required
                    partner, words = None, None
                units.append(unit("stain", name, channel=name, channels=[name],
                                  partner=partner, partner_words=words, readings=[],
                                  stain_read=1, rereads=bool(stain.STAIN["rereads"])))
    return units


# -- the shared loop, bound to QC -----------------------------------------------------


class QCTools(session_tools.SessionTools):
    NEXT = "qc.next"
    ANSWER = "qc.answer"
    STATUS = "qc.session_status"
    FINISH = "qc.session_finish"
    REPORT = "qc.report"
    BULK = "qc.session_bulk"
    STATE = STATE
    FINISHED_STATES = schemas.FINISHED_STATES
    TERMINAL_STATES = schemas.TERMINAL_STATES
    LOOK_KINDS = schemas.LOOK_KINDS
    UNIT_NOUN = "candidate"
    # `QCEngine.next_ready` names no reader: a reader's own candidate, the one
    # it follows on, is one the scan of every candidate would give anyone.
    IDLE_SHARED = True

    def store(self):
        from plexora.plugins.qc.server.engine import store

        return store()

    def engine_for(self, call, session_id, *, st=None, save=True):
        from plexora.plugins.qc.server.engine import engine_for

        return engine_for(call, session_id, st=st, save=save)

    def announce(self, call, record, session_id, event, /, **payload):
        _announce(call, record, session_id, event, **payload)

    def phase_for(self, record, *, mirroring=False):
        from plexora.plugins.qc.server.engine import phase_for

        return phase_for(record, mirroring=mirroring)

    def summary_of(self, record):
        from plexora.plugins.qc.server.engine import summary_of

        return summary_of(record)

    def unit_word(self, ref):
        if ref.get("type") == "check":
            return str(ref.get("id")).replace(":", " on ")
        return str(ref.get("id")) if ref.get("type") != "candidate" else "a region"

    def subject(self, packet):
        try:
            return packet_subject(packet) or super().subject(packet)
        except Exception:  # an event's wording never breaks a session
            return super().subject(packet)

    def issued_extra(self, packet):
        try:
            return {"evidence": packet_evidence(packet)}
        except Exception:
            return {}

    def answered_extra(self, outcome, closed, kind):
        try:
            text = answer_narration(outcome, closed, kind)
        except Exception:
            text = ""
        return {"narration": text} if text else {}

    def unit_row(self, unit):
        keys = ("type", "id", "state", "reason", "channel", "class_hint", "class", "action",
                "roi_id", "score", "cycle", "module", "check", "threshold", "offset_steps",
                "threshold_source")
        return {k: unit.get(k) for k in keys if unit.get(k) is not None}

    def closed_event(self, unit):
        return {"unit": unit.get("id"), "unit_type": unit.get("type"), "state": unit["state"],
                "reason": unit.get("reason"), "channel": unit.get("channel"),
                "outcome_text": LABELS["outcomes"].get(unit["state"], unit["state"]),
                "marker": unit.get("channel") or unit.get("id")}

    def mirror_run(self, call, session_id, packet):
        from plexora.plugins.qc.server import mirror_script

        return mirror_script.run(call, session_id, packet)

    def mirror_teardown(self, call, session_id, reason):
        from plexora.plugins.qc.server import mirror_script

        return mirror_script.run_teardown(call, session_id, reason)

    def record_limit_answers(self, st, session_id, record, answers):
        return record_limit_answers(st, session_id, record, answers)

    def guide(self, reading, known=None):
        return _guide(reading, known)

    def delegate_block(self, record, session_id):
        """How an agent hands QC's packets out (`plexora.ai.delegation`): when
        the user's models file maps a QC task, one worker per model, each
        passing `parallel` so the models' workers answer side by side; else,
        when the session's work fills more than one lane, one worker per lane
        (`lanes`, at most `DELEGATE_LANES`), each its own reader. A one-lane
        session is answered in the coordinator's conversation."""
        from plexora.ai import delegation, models_config

        if record.get("state") in self.FINISHED_STATES:
            return {}
        lanes = max(1, min(DELEGATE_LANES, int((record.get("options") or {}).get("lanes") or 1)))
        if not models_config.mapped("qc") and lanes <= 1:
            return {}
        return {"delegate": delegation.block("qc_worker", session_id=session_id, lanes=lanes)}

    def status_extra(self, engine, detail="brief"):
        record = engine.record
        residual = record.get("residual") or []
        out = {"result_id": record.get("result_id"),
               "checks": {u["id"]: {"check": u.get("check"), "state": u["state"],
                                    "reason": u.get("reason"),
                                    "threshold": u.get("threshold"),
                                    "threshold_source": u.get("threshold_source"),
                                    "offset_steps": u.get("offset_steps")}
                         for u in record["units"].values() if u.get("type") == "check"},
               "scan": {k: {kk: v.get(kk) for kk in ("fingerprint", "reused", "tissue",
                                                     "skipped_detectors", "cycles")}
                       for k, v in (record.get("scan") or {}).items()},
               # Found but not pursued: the top rows (the rest were a session
               # with ~90 of them, most of it candidates nobody will ask
               # about) plus totals, which `detail=full` keeps as the whole
               # list.
               "residual": residual if detail == "full" else residual[:MAX_RESIDUAL_ROWS],
               "residual_totals": {"rows": len(residual),
                                   "candidates": sum(int(r.get("n") or 0) for r in residual),
                                   "cells": sum(int(r.get("cells") or 0) for r in residual)}}
        if detail == "full":
            out["strictness"] = record.get("strictness")
            out["vocabulary"] = {"terminal_states": list(schemas.TERMINAL_STATES),
                                 "artifact_classes": list(schemas.AGENT_CLASSES)}
        return out

    def brief_unit(self, unit):
        """A candidate as the agent card names one ("Nucleus2 · cross-cycle
        registration error · warn", with its ROI once written); a check by
        its channel; nothing for a channel (its state says it)."""
        if unit.get("type") == "candidate":
            klass = unit.get("class") or unit.get("class_hint")
            parts = (unit.get("channel"), schemas.CLASS_WORDS.get(klass, klass),
                     schemas.ACTION_WORDS.get(unit.get("action"), unit.get("action")),
                     unit.get("roi_id"))
            return " · ".join(str(p) for p in parts if p) or None
        if unit.get("type") == "check":
            return unit.get("channel")
        return None

    def brief_extra(self, engine):
        """The result the session writes, each check's state, and how much
        the scan found that nobody pursued (its rows are `detail: full`'s)."""
        record = engine.record
        residual = record.get("residual") or []
        out = {"result_id": record.get("result_id"),
               "checks": {u["id"]: u["state"] for u in record["units"].values()
                          if u.get("type") == "check"}}
        if residual:
            out["residual_totals"] = {"rows": len(residual),
                                      "candidates": sum(int(r.get("n") or 0) for r in residual),
                                      "cells": sum(int(r.get("cells") or 0) for r in residual)}
        return out

    def status_input_model(self):
        return StatusInput

    def commit(self, call, engine):
        written = []
        engine.options["mode"] = "apply"
        try:
            for unit in engine.units_of("candidate"):
                if unit.get("proposed") and unit["state"] in schemas.WRITTEN_STATES:
                    unit["proposed"] = False
                    klass = "uncertain_manual_review" \
                        if unit["state"] == "manual_review_recommended" else unit.get("class")
                    op = engine.write_candidate(unit, klass=klass,
                                                action=unit.get("action") or "warn")
                    if op:
                        written.append(op)
        finally:
            engine.options["mode"] = "propose"
        return written

    def on_finished(self, call, engine, action, out):
        from plexora.plugins.qc.server import finalize

        out["result"] = finalize.finish_result(call, engine, action)


def packet_subject(packet) -> str:
    """What the agent card names a packet by: the candidate's label, class and
    channel ("c7 · excessive background · CD3"), the channels of an audit, the
    kind of a cell look."""
    evidence = packet.get("evidence") or {}
    candidate = evidence.get("candidate") or {}
    if candidate:
        words = schemas.CLASS_WORDS.get(candidate.get("class_hint"), "")
        channels = candidate.get("channels") or []
        if isinstance(channels, str):
            # A compacted set (`packets._channel_token`): "cycle 2", "all_channels".
            where = "every channel" if channels == "all_channels" else channels
        else:
            where = ", ".join(channels[:2]) + (f" +{len(channels) - 2}"
                                               if len(channels) > 2 else "")
        return " · ".join(p for p in (candidate.get("label"), words, where) if p)
    batch = evidence.get("candidates") or []
    if batch and isinstance(batch, list):  # an audit's are a dict keyed by label
        labels = [c.get("label") for c in batch if c.get("label")]
        classes = {schemas.CLASS_WORDS.get(c.get("class_hint"), "") for c in batch} - {""}
        return " · ".join(p for p in (", ".join(labels),
                                      classes.pop() if len(classes) == 1 else
                                      f"{len(batch)} candidates") if p)
    if packet.get("kind") == "channel_audit":
        rows = evidence.get("rows") or []
        names = [r.get("channel") for r in rows if r.get("channel")]
        if len(names) <= 3:
            return ", ".join(names)
        return f"{len(names)} channels"
    if packet.get("kind") == "final_qc_review":
        return "the whole image"
    if packet.get("kind") == "visual_scan":
        return "the whole tissue, large artifacts"
    if packet.get("kind") == "stain_check":
        return f"{evidence.get('marker') or 'a marker'}, is the stain real"
    if packet.get("kind") == "score_review":
        words = schemas.CHECK_WORDS.get(evidence.get("check"), evidence.get("check") or "")
        # Segmentation QC scores the mask; the Artifact Detector, every channel.
        on = evidence.get("channel") or ("the mask" if evidence.get("check") == "segmentation"
                                         else "every channel")
        return " · ".join(p for p in (words, on) if p)
    return ""


def packet_evidence(packet) -> list:
    """The packet's images, as the agent card shows them: each one by the
    artifact id `GET /agent/v1/captures/<id>` serves -- the exact picture the
    model was sent, whether or not a viewer is mirrored."""
    from plexora.plugins.qc.server import packets

    label = packets.evidence_label(packet)
    out = []
    for image in packet.get("images") or []:
        artifact_id = image.get("artifact_id")
        if not artifact_id:
            continue
        out.append({"artifact_id": str(artifact_id), "role": image.get("role"),
                    "caption": str(image.get("caption") or label or "")[:300],
                    "title": label, "width": image.get("width"),
                    "height": image.get("height")})
    return out


_VERBS = {"confirmed_exclude": "confirmed", "confirmed_warn": "confirmed",
          "confirmed_noted": "confirmed", "dismissed": "dismissed", "merged": "merged",
          "manual_review_recommended": "left for manual review", "user_kept": "kept as yours"}


def answer_narration(outcome, closed, kind) -> str:
    """The answer in the user's words: what it closed ("c7 confirmed:
    excessive background, warn"), else what it moved on."""
    lines = []
    for unit in closed or []:
        state = unit.get("state")
        if unit.get("type") == "candidate":
            name = unit.get("label") or "A region"
            words = schemas.CLASS_WORDS.get(unit.get("class") or unit.get("class_hint"), "")
            if state in ("dismissed",):
                lines.append(f"{name} dismissed: not an artifact")
            elif state in _VERBS:
                action = schemas.ACTION_WORDS.get(unit.get("action"), unit.get("action"))
                detail = ", ".join(p for p in (words, action) if p)
                lines.append(f"{name} {_VERBS[state]}" + (f": {detail}" if detail else ""))
            else:
                lines.append(f"{name} {LABELS['outcomes'].get(state, state)}")
        elif unit.get("check") == "stain" and unit.get("verdict"):
            lines.append(f"{unit.get('channel')} stain: {unit['verdict']}")
        else:
            name = unit.get("channel") or unit.get("id") or "A unit"
            lines.append(f"{name} {LABELS['outcomes'].get(state, str(state).replace('_', ' '))}")
    if lines:
        text = "; ".join(lines[:4])
        return text + (f" (+{len(lines) - 4} more)" if len(lines) > 4 else "") + "."
    state = (outcome or {}).get("state")
    if kind == "channel_audit":
        return "Channel audit read; the flagged regions are looked at next."
    if kind == "stain_check":
        verdict = (outcome or {}).get("verdict")
        if verdict:
            return f"Stain check: {verdict}."
        if int((outcome or {}).get("reading") or 1) >= 2:
            return "Stain check: the two readers differ; a third, blind reader decides."
        return "Stain check: read as failed; a second, blind reader looks next."
    if kind == "visual_scan":
        found = (outcome or {}).get("regions") or {}
        n = int(found.get("written") or 0)
        return (f"Visual pass done: {n} region{'s' if n != 1 else ''} outlined on the overview."
                if n else "Visual pass done: nothing more to outline.")
    if kind == "score_review":
        moved = (outcome or {}).get("offset_steps")
        if (outcome or {}).get("state") == "awaiting_score_review":
            return f"Bar moved a step ({moved:+d} from the automatic one); looking again."
        found = (outcome or {}).get("regions") or {}
        return (f"Check settled: {found.get('decided', 0)} region(s) decided, "
                f"{found.get('to_confirm', 0)} to confirm.")
    if state:
        return f"Answer taken: {str(state).replace('_', ' ')}."
    return ""


TOOLS = QCTools()
StatusInput = session_tools.status_input(schemas.LIMIT_DECISIONS)


def record_limit_answers(st, session_id, record, answers) -> dict:
    """Merge `{unit key | candidate id: continue | stop}` into the control file."""
    keys = {}
    by_id = {u.get("id"): k for k, u in record["units"].items()}
    for name, decision in (answers or {}).items():
        if name in record["units"]:
            keys[name] = decision
        elif name in by_id:
            keys[by_id[name]] = decision
        else:
            raise AgentError("invalid_input", f"{name!r} is not a unit of this session",
                             detail={"units": sorted(by_id)[:50]})
    st.update_control(session_id, lambda control: {
        "limit_answers": {**(control.get("limit_answers") or {}), **keys}})
    return keys


def bulk(call, inp):
    from plexora.plugins.qc.server import bulk as bulk_pass

    return bulk_pass.run(call, inp)


def next_packet(call, inp):
    return TOOLS.next_packet(call, inp)


def answer(call, inp):
    return TOOLS.answer(call, inp)


def status(call, inp):
    return TOOLS.status(call, inp)


def finish(call, inp):
    return TOOLS.finish(call, inp)


class ReportInput(AgentModel):
    session_id: str | None = Field(None, description="A session; or give `project` for its "
                                   "active result.")
    project: str | None = None
    format: Literal["html", "pdf", "both"] = "both"


def qc_report(call, inp):
    from plexora.plugins.qc.server import report

    return report.write_report(call, session_id=inp.session_id, project=inp.project,
                               fmt=inp.format)


def capabilities():
    def cap(**kwargs):
        kwargs.setdefault("tags", TAGS)
        kwargs.setdefault("entitlement", "ai:qc:session")
        return Capability(owner=OWNER, version="1", **kwargs)

    return [
        cap(name="qc.session_start", tool_name="qc_session_start",
            purpose="Quality-control an image automatically. Starts a QC session: every "
                    "channel is scanned and candidate artifacts found deterministically (a "
                    "job); you then audit every channel at a glance and judge the candidates, "
                    "one packet at a time, through qc_next / qc_answer. Confirmed artifacts "
                    "become ROIs, traced to the artifact's own pixels inside the outline "
                    "you judged; cells get pass/fail.",
            permission="reversible_write", input_model=QCSessionOptions, handler=start,
            writes=("rois", "qc"), persistent=True, egress="metadata",
            reads=("image", "table", "mask", "rois")),
        cap(name="qc.session_bulk", tool_name="qc_session_bulk",
            purpose="The deterministic pass of a QC session (started by qc_session_start; "
                    "call it yourself only to resume one).",
            permission="reversible_write", input_model=session_tools.BulkInput, handler=bulk,
            writes=("qc",), persistent=True, execution="job", egress="aggregates",
            reads=("image", "table")),
        cap(name="qc.next", tool_name="qc_next",
            purpose="The QC session's next decision packet: one question, compact numbers, "
                    "at most two images, and the answer schema. The same packet again if it "
                    "is still unanswered.",
            permission="reversible_write", input_model=session_tools.NextInput,
            handler=next_packet, writes=("rois", "qc"), persistent=True, visual_output=True,
            egress="rendered_pixels", reads=("image", "table", "mask", "rois")),
        cap(name="qc.answer", tool_name="qc_answer",
            purpose="Answer the outstanding QC packet with a typed judgement; the server "
                    "moves the channel or region on (writing its ROI when it is decided) and "
                    "returns the next packet.",
            permission="reversible_write", input_model=session_tools.AnswerInput,
            handler=answer, writes=("rois", "qc"), persistent=True, visual_output=True,
            egress="rendered_pixels", reads=("image", "table", "mask", "rois")),
        cap(name="qc.session_status", tool_name="qc_session_status",
            purpose="A QC session: its progress, the channels, regions and checks still "
                    "open or left for a person and why, each check's state and its limit "
                    "questions (detail=full: everything else it holds); or the recent "
                    "sessions. Can pause or resume it.",
            permission="read", input_model=StatusInput, handler=status, egress="aggregates",
            cacheable=False),
        cap(name="qc.session_finish", tool_name="qc_session_finish",
            purpose="Finish a QC session: close it (its result becomes the project's active "
                    "QC), commit a propose-mode session's regions, cancel its scan, or roll "
                    "back every region it wrote.",
            permission="reversible_write", input_model=session_tools.FinishInput,
            handler=finish, writes=("rois", "qc"), persistent=True, egress="aggregates"),
        cap(name="qc.report", tool_name="qc_report",
            purpose="The QC report, HTML and/or PDF: every channel, every region with its "
                    "class and action, the excluded tissue and cells with their "
                    "denominators, the provenance.",
            permission="read", input_model=ReportInput, handler=qc_report,
            egress="rendered_pixels", reads=("rois", "qc", "image"),
            tags=TAGS + ("report", "pdf", "html", "review", "provenance")),
    ]
