"""The decision loop: an Auto Gating or AutoQC session answered by the harness.

Deterministic Python is the coordinator. The model never sees a tool list:
each packet the session engine serves becomes ONE structured-output call
whose schema is that packet kind's answer model, and the answer is validated
locally before `<kind>_answer` gets it.

One loop serves every decision workflow. A `Workflow` names what differs --
the session's capabilities, the plugins they live in, the answer models, the
cached prefix, what a "unit" of a packet is, the gateway feature -- and
`DecisionRun` is the rest: `GatingRun` (feature `gating`, units = markers)
and `QCRun` (feature `qc`, units = channels) are the two bindings.

Rolling workers keep the cost linear. A worker is a fresh message list that
starts from the cached prefix (identity + skill + reading guide, `prefix.py`)
and carries only its own packets; it is retired after `units_per_worker`
units, `max_packets_per_worker` packets or `context_tokens_per_worker` tokens
of context, whichever comes first. One conversation answering n packets
re-reads ~n^2 tokens (the 2026-10-01 live run: 480k tokens of context by the
end); a worker per marker keeps every call under ~25k.

Money: the session is declared to the gateway as a run (one unit per marker
or channel), so the user is quoted and capped before anything is spent. When
the gateway refuses for credit, the session is PAUSED, not abandoned:
`resume_session=` picks it up where it stopped (and lifts the pause).

The user's own pause (Pause or Take over in the viewer) is different: the
run PARKS -- its thread waits, probing the session about once a second, and
goes on from the same packet when the user resumes, on the same gateway run
and quote. An answer refused because the pause landed while its model call
was out is submitted again once the pause lifts, so it is never paid twice.
A stop while parked ends the run as a stop does. A run from the viewer waits
the same way on a limit question (`waiting_for_user`: every open marker has
used its allowance and the evidence says to go on) until the user answers
the card (`_await_answer`); one on a command line ends there, kept open.

The set-up comes before any model (`_collect_setup`). Which column holds the
cell id, which matrix to gate and whether to log1p it are the user's or the
values' to say, so the run settles them deterministically first -- with the
function the session's start uses (`capabilities_session.prepare`) -- and only
then interprets the note, starts the session and quotes. What the values
cannot settle: a run from the viewer (`on_setup` `wait`) waits for the user's
set-up form, which the launching tab opens (`ai_setup`); one on a command line
(`fail`) fails saying what is missing and how to supply it (`StartRefused`).
The one model call allowed before that reads a matrix whose values are
readable but unclear, from its numbers, when it is all that is left
(`plexora.ai.harness.expression`); `prepare` checks the reading again. The
session still checks for itself (`setup: wait|fail`): should the set-up change
between the two, it waits in `needs_setup` and the run with it (`_await_setup`).

Parallel markers (gating, `parallel_markers` > 1): that many lanes answer the
one session at once, each a reader of its own (`gating_next(reader=...,
parallel=N)`) with its own rolling workers. The engine decides what may be
out side by side -- a marker waits for the partners it is judged beside, the
set-up packets and audit strips go out alone -- and refuses an answer whose
partner gates changed while it was out (`reissue`), so the gates are the
serial run's. The first lane's first call warms the cached prefix before the
others start (`Scheduler.stagger_first`), so it is written once.
"""

from __future__ import annotations

import logging
import math
import threading
import time
import uuid
from dataclasses import dataclass, field, replace

from spatialagents import gateway as _gateway
from spatialagents.wire import (ModelRequest, ModelResponse, Usage, canonical, image_block, text_block,
                               with_breakpoints)

from plexora import _work
from plexora.ai import tasks
from plexora.ai.context import ContextRefused
from plexora.ai.harness import cache_plan, prefix, schema
from plexora.ai.harness.gateway import GatewayClient, GatewayError
from plexora.ai.harness.trace import TraceStore

log = logging.getLogger("plexora.ai.harness")

#: Packet fields the model does not need: the schema is in the guide and in
#: `output_schema`; the budget, narration and mirror are for the people
#: watching, `answer_with` for an agent that calls tools.
HIDDEN = ("answer_schema", "budget", "narration", "answer_with", "mirror")
#: Seconds between two looks at a session the user paused (`DecisionRun._park`).
PARK_POLL_S = 1.0
#: Keeping the provider's five-minute prompt cache alive while a run waits
#: (the bulk pass, another lane, the user's pause): after this long since the
#: lane's last call BEGAN -- the cache's lifetime runs from a request's start --
#: its last request is sent again with `max_tokens` 1, a read that restarts
#: the five minutes for a tenth of a write (spatialagents' chat keep-warm,
#: 54ffae2, for these runs). Below the TTL by more than one `wait_s` poll, so
#: a check that lands late still pings in time.
KEEP_WARM_AFTER_S = 240.0
#: Past this the entry has expired: a ping would only write it again.
CACHE_TTL_S = 300.0
#: The smallest last request worth keeping warm (a miss on less costs little).
KEEP_WARM_MIN_TOKENS = 4_000
#: A ping that read less than this share of its input from cache found the
#: cache gone (or never written): the run stops pinging that lane.
KEEP_WARM_HIT_SHARE = 0.9
#: The whole user turn of a prefix-only keep-warm ping.
KEEP_WARM_TEXT = "Keep-alive: reply with anything."
#: A declared run may make so many calls (the gateway's envelope: QC 3 per
#: channel + 10), and a keep-warm ping is one. At most this share of them go
#: on pings, and none once fewer than `KEEP_WARM_RESERVE` of them are left:
#: idle lanes each pinging their own worker took 39 of a 163-call QC run's
#: calls, and the run paused `run_envelope_exceeded` with 12 candidates and
#: its final review to go (LSP35766A, 2026-12-01).
KEEP_WARM_ENVELOPE_SHARE = 0.05
KEEP_WARM_RESERVE = 0.15
#: Why a paused run's gateway run cannot be resumed on: its calls are spent,
#: or it was closed or ran out of time (`_open_gateway_run`).
SPENT_RUN_CODES = ("run_envelope_exceeded", "run_closed")
#: Seconds between two looks at a session waiting on the user's set-up form
#: (`DecisionRun._await_setup`): a form takes a person tens of seconds.
SETUP_POLL_S = 2.0
#: Seconds between two reminders that a run waits on the form (`_wait_for_form`).
SETUP_REMIND_S = 10.0
#: Refusals that pause the session for the user instead of failing it: the
#: platform's (`biocognia.codes.PAUSE_CODES` -- credits, the organisation's,
#: member's and product's monthly caps, the run's envelope, AI switched off or
#: not licensed), and the harness's own -- a provider still down after its
#: retries, a closed run, the dev route refused, no licence on this device.
#: spatialagents', so a conversation pauses on exactly these too.
#: The gateway's own per-device rate limit too (`rate_limited`), once the
#: client's retries are spent: several lanes can reach it where one never
#: did, and a run that stops there resumes where it stopped, not failed.
PAUSE_CODES = tuple(_gateway.PAUSE_CODES) + ("rate_limited",)
#: The retry codes that say "too many calls at once" (`_Throttle`).
RATE_CODES = ("rate_limited", "provider_rate_limited")
#: Clean calls in a row after which a throttled run takes back one lane.
THROTTLE_RECOVER_AFTER = 10
#: The pauses that money or a raised cap answers ("add credits, then resume").
CREDIT_CODES = _gateway.CREDIT_CODES
#: A stream that broke mid-answer (`interrupted`: the connection dropped, or
#: the gateway went silent) is asked again this many times, each a fresh call
#: (a new attempt, so a new idempotency key), after these waits, before the
#: run stops. The shared client never retries it -- the call reached the
#: provider and may already be settled -- so the broken call can cost once
#: more; stopping a whole session for a dropped connection costs the user far
#: more (2026-11-24: "connection to AI gateway dropped, had to resume").
INTERRUPTED_RETRIES = 2
INTERRUPTED_WAIT_S = (2.0, 10.0)
FINISHED = ("done", "cancelled", "rolled_back", "failed")
#: How a run may end and still be resumed: its gateway run stays open.
KEPT_OPEN = ("paused", "waiting_for_user")
TOKENS_PER_IMAGE = 1600
#: The output cap of a packet whose kind no task maps (tasks.yaml's usual cap).
DEFAULT_MAX_TOKENS = 16_000
#: Blank characters in a row that end an answer: grammar-constrained JSON lets a
#: model emit whitespace between tokens, and some (SayGM's TEE models, with many
#: images in context) then emit nothing else until max_tokens -- minutes and
#: thousands of tokens. JSON's own indentation never runs this long.
RUNAWAY_BLANK = 256
#: Characters of answer text after which a packet's reply is cut off. Every
#: valid packet answer so far is under ~2,800 tokens (~11,000 characters); a
#: reply past this is going nowhere -- b015 LSP35766A's stain checks
#: (2026-11-24) ran to the 16,000-token limit half the time, ~70 credits each,
#: and were thrown away. Cutting it saves most of that spend.
REPLY_CHAR_CAP = 20_000


class _Runaway(Exception):
    def __init__(self, text: str, why: str = "blank"):
        super().__init__("the reply ran on in blank space" if why == "blank"
                         else f"the reply ran past {REPLY_CHAR_CAP} characters")
        self.text = text
        self.why = why


class _Cut(Exception):
    """The user stopped the session while this reply streamed: the stream is
    closed, so the gateway settles only what was streamed, and the answer is
    never applied (a stopped session takes none)."""


#: Seconds between two looks at a session's stop flag while a reply streams.
STOP_LOOK_S = 1.0
#: The longest lanes wait for a task's first call before calling that task
#: themselves (`DecisionRun._await_warm`): its reply's first piece says the
#: prompt was read and the prefix cached; a model that reasons before it
#: writes says nothing for a minute or more, and a prompt is read in seconds.
WARM_WAIT_S = 8.0


def _runaway_guard(stopped=None, on_first=None):
    """An `on_delta` that stops a reply once it has run RUNAWAY_BLANK blank
    characters, or REPLY_CHAR_CAP characters in all -- or, given `stopped`,
    once that says the user stopped the session (looked at once a second).
    `on_first` is called at the reply's first piece: the prompt has been read,
    so the provider has written its cache."""
    seen: list[str] = []
    blank = 0
    total = 0
    looked = [time.monotonic()]

    def on_delta(piece: str) -> None:
        nonlocal blank, total
        if on_first is not None and not seen:
            on_first()
        if stopped is not None and time.monotonic() - looked[0] >= STOP_LOOK_S:
            looked[0] = time.monotonic()
            if stopped():
                raise _Cut()
        seen.append(piece)
        total += len(piece)
        stripped = piece.rstrip()
        blank = blank + len(piece) if not stripped else len(piece) - len(stripped)
        if blank >= RUNAWAY_BLANK:
            raise _Runaway("".join(seen))
        if total >= REPLY_CHAR_CAP:
            raise _Runaway("".join(seen), why="long")
    return on_delta


#: What a packet's pointer into the guide's `answer_schemas` becomes.
OWN_SCHEMA = {"see": "this call's answer schema"}


def _own_schema(value):
    if isinstance(value, dict) and set(value) == {"see"} \
            and str(value["see"]).startswith("reading_guide.answer_schemas"):
        return OWN_SCHEMA
    return value


# -- the workflows -----------------------------------------------------------------------


class Workflow:
    """What one decision workflow binds the loop to."""

    name = ""
    plugins: tuple = ()
    START = NEXT = ANSWER = STATUS = FINISH = ""
    #: The gateway's run feature and the request context's names.
    feature = ""
    agent = ""
    workflow = ""
    unit_noun = "unit"
    #: Whether the session engine takes several readers at once (`parallel_markers`).
    parallel = False
    #: The most lanes the workflow's next/answer tools take (`parallel`).
    max_lanes = 1
    #: Whether the run collects the project's set-up before any model call
    #: (`DecisionRun._collect_setup`: gating's columns and matrix).
    collects_setup = False
    #: Packet kinds each answered by a worker of their own, never written to
    #: the cache (`_rotate_if_due`, `_last_in_worker`): kinds whose packets
    #: are whole and independent by design (a blind reading, a look that
    #: carries its own evidence), so no later call reads their turn. Sharing a
    #: worker only re-read the earlier packets at every call and paid the
    #: cache-write premium on each new one.
    solo_kinds: frozenset = frozenset()

    def prefix(self) -> list:
        raise NotImplementedError

    def guide_version(self) -> str:
        raise NotImplementedError

    def selected(self, options) -> list | None:
        """The units the user picked (markers, channels), or None for all."""
        return None

    def start_arguments(self, options) -> dict:
        raise NotImplementedError

    def units_started(self, started: dict, options) -> int:
        return int(started.get("n_units") or len(self.selected(options) or ()) or 1)

    def resume_units(self, state: dict, options) -> int:
        """The units a resume quoted afresh is declared for, from the
        session's full status (`DecisionRun._declare_resume`)."""
        return self.units_started(state, options)

    def context_terms(self, invoke, options) -> list | None:
        """The units a free-text note may name (`plexora.ai.context.Term`),
        or None when this workflow takes no note."""
        return None

    def context_arguments(self, interpretation, terms) -> dict:
        """The start arguments a settled note becomes."""
        return {}

    def units_of(self, packet: dict) -> set:
        """The names a packet concerns, for worker rotation."""
        raise NotImplementedError

    def resume_lanes(self, run) -> int | None:
        """The lanes a resumed session is answered with, when the options
        name none (a start says it in `lanes`; a resume has no start)."""
        return None

    def answer_models(self):
        raise NotImplementedError

    def events(self):
        """The workflow's `plexora.agent.sessions.events.Events` binding."""
        raise NotImplementedError

    def schema_for(self, kind: str, task: str | None = None, packet: dict | None = None) -> dict | None:
        """The output schema a packet is sent: the form `packet` asks for when
        its answer has forms, else its task's one schema when the task's kinds
        fit one (`schema.for_task`), else its kind's own (`schema.for_packet`)."""
        return schema.for_packet(kind, task, self.name, packet)

    def model_schema(self, kind: str) -> dict | None:
        return schema.model_schema(kind, self.name)


class GatingWorkflow(Workflow):
    name = "gating"
    plugins = ("gating",)
    START, NEXT, ANSWER = "gating_session_start", "gating_next", "gating_answer"
    STATUS, FINISH = "gating_session_status", "gating_session_finish"
    feature, agent, workflow, unit_noun = "gating", "gating_worker", "auto_gating", "marker"
    parallel = True
    #: gating_next's own cap (`capabilities_session.MAX_PARALLEL`).
    max_lanes = 8
    collects_setup = True
    #: A look carries its own cells and evidence (`evidence: full`), a stain
    #: or strip reading is read blind: none needs the turns before it.
    solo_kinds = frozenset({"cell_panel", "qc_confirm", "t1_strip"})
    #: The session's `purpose` (`capabilities_session.SessionOptions`): what
    #: its set-up asks for (`capabilities_session.setup_images`).
    purpose = "gating"

    def prefix(self):
        return prefix.gating_prefix()

    def guide_version(self):
        return prefix.guide_version()

    def selected(self, options):
        return getattr(options, "markers", None)

    def start_arguments(self, options):
        # evidence "full": rolling workers are fresh conversations, so a packet
        # may never point (`as_in`) at one a predecessor was sent.
        # `setup`: the set-up form is the user's to answer, never this
        # harness's model -- waited for in the viewer, refused on a command line.
        # sheets "full" for the same reason: a trimmed context sheet leaves out
        # rows the session showed before, to whichever worker it went.
        arguments = {"scope": "project", "project": options.project, "mode": options.mode, "reading": "once",
                     "evidence": "full", "sheets": "full", "agent": _agent(options),
                     "known_guide": self.guide_version(), "setup": options.on_setup}
        if getattr(options, "dataset", None):
            arguments.pop("project")
            arguments.update(scope="dataset", dataset=options.dataset)
        if self.selected(options):
            arguments["markers"] = list(self.selected(options))
        if options.parallel_markers:
            arguments["lanes"] = int(options.parallel_markers)
        return arguments

    def units_started(self, started, options):
        if getattr(options, "dataset", None):
            # A dataset's session counts a unit per marker and image itself.
            return max(1, super().units_started(started, options))
        # A marker no image channel matches (a start with `force`) is skipped,
        # never gated: it is not quoted either. One image here (project scope),
        # so an unmatched marker is one unit.
        unmatched = len((started.get("channels") or {}).get("unmatched") or ())
        return max(1, super().units_started(started, options) - unmatched)

    def units_of(self, packet):
        return {str(u.get("marker")) for u in packet.get("units") or () if isinstance(u, dict)}

    def context_terms(self, invoke, options):
        from plexora.ai.context import Term

        panel = _ok(invoke("gating.get_panel_context", {"project": options.project}))
        # The markers a session gates by default: context markers (a nuclear
        # stain) are left out, exactly as gating_session_start does.
        return [Term(name=m, canonical=e.get("canonical"), lineage=e.get("lineage"))
                for m, e in (panel.get("entries") or {}).items() if e.get("role") != "context"]

    def context_arguments(self, interpretation, terms):
        """The note becomes the session's `biology` (the user's words, the
        interpretation beside them) and, for an explicit restriction only,
        its `markers`. Naming markers or populations never narrows the run."""
        biology = {"tissue": interpretation.tissue, "disease": interpretation.disease,
                   "notes": interpretation.notes(), "original": interpretation.original_text,
                   "interpretation": interpretation.as_dict()}
        arguments = {"biology": {k: v for k, v in biology.items() if v}}
        if interpretation.scope == "selected_markers":
            if not interpretation.requested:
                raise ContextRefused("The note asks to gate only some markers, but none of them "
                                     "is in this panel. Check the names and start again.")
            arguments["markers"] = list(interpretation.requested)
        elif interpretation.excluded:
            arguments["markers"] = [t.name for t in terms if t.name not in interpretation.excluded]
        return arguments

    def answer_models(self):
        from plexora.plugins.gating.server.autogate import answers

        return answers.Answer

    def events(self):
        from plexora.plugins.gating.server.autogate import events

        return events.EVENTS


class ContrastWorkflow(GatingWorkflow):
    """Auto contrast on its own (`contrast_session_start`): the set-up and one
    contrast grid per batch of markers, through the gating session loop. The
    grids are the task a gating session's contrast check is (`gating.display`),
    so the gateway prices them as gating: one unit per grid, not per marker."""
    name = "contrast"
    START = "contrast_session_start"
    parallel = False
    #: An image with no cell table has nothing to set up: its cells are
    #: found in the image.
    purpose = "contrast"

    def start_arguments(self, options):
        arguments = {"scope": "project", "project": options.project, "reading": "once",
                     "agent": _agent(options), "known_guide": self.guide_version(),
                     "setup": options.on_setup}
        if self.selected(options):
            arguments["markers"] = list(self.selected(options))
        return arguments

    def units_started(self, started, options):
        return contrast_grids(super().units_started(started, options))

    def context_terms(self, invoke, options):
        # No note: a contrast run has no biology to narrow.
        return None


def contrast_grids(markers: int) -> int:
    """How many contrast grids a run over `markers` markers asks at most (one
    per `display_batch`): the units an auto-contrast run is priced in."""
    from plexora.plugins.gating.server.autogate.schemas import ENGINE

    batch = int(ENGINE["display_batch"])
    return max(1, -(-int(markers) // batch))


class QCWorkflow(Workflow):
    name = "qc"
    plugins = ("roi", "qc")
    START, NEXT, ANSWER = "qc_session_start", "qc_next", "qc_answer"
    STATUS, FINISH = "qc_session_status", "qc_session_finish"
    feature, agent, workflow, unit_noun = "qc", "qc_worker", "auto_qc", "channel"
    #: Several packets out at once: the session engine hands out side by side
    #: only decisions no pending answer can change (`QCEngine.next_ready`).
    parallel = True
    #: qc_next's cap (`session_tools.MAX_PARALLEL`); the start says how many
    #: lanes the session's work can fill (`capabilities_session.lanes_for`).
    max_lanes = 32
    #: A stain reading is blind by design (another marker's verdict in view
    #: only works against that); the visual pass and the final review are one
    #: packet each.
    solo_kinds = frozenset({"stain_check", "visual_scan", "final_qc_review"})

    def prefix(self):
        return prefix.qc_prefix()

    def guide_version(self):
        return prefix.qc_guide_version()

    def selected(self, options):
        return getattr(options, "channels", None)

    def start_arguments(self, options):
        # agent_tools False: this harness's workers answer packets and call no
        # tool, so the visual pass asks them to list what they see.
        arguments = {"project": options.project, "mode": options.mode, "reading": "once",
                     "agent": _agent(options), "known_guide": self.guide_version(), "agent_tools": False}
        if self.selected(options):
            arguments["channels"] = list(self.selected(options))
        if options.parallel_markers:
            arguments["lanes"] = int(options.parallel_markers)
        return arguments

    def units_started(self, started, options):
        # The gateway's QC unit is a channel (catalog.ts FEATURES.qc); the
        # session's own units also count checks, candidates and the final look.
        return max(1, len(started.get("channels") or self.selected(options) or ()))

    def resume_units(self, state, options):
        # The status names no channel list: its channel units are counted.
        total = (((state.get("progress") or {}).get("by_type") or {}).get("channel") or {}).get("total")
        return max(1, int(total)) if total else self.units_started(state, options)

    def units_of(self, packet):
        return {f"{u.get('type')}:{u.get('id')}" for u in packet.get("units") or () if isinstance(u, dict)}

    def resume_lanes(self, run):
        from plexora.plugins.qc.capabilities_session import lanes_for

        try:
            state = _ok(run._invoke(self.STATUS, {"session_id": run.session_id, "detail": "full"}))
            requested = (state.get("options") or {}).get("lanes")
        except Exception:                 # noqa: BLE001 -- the default then
            requested = None
        return lanes_for(requested)

    def answer_models(self):
        from plexora.plugins.qc.server import answers

        return answers.Answer

    def events(self):
        from plexora.plugins.qc.server import events

        return events.EVENTS


def _agent(options) -> str:
    """The session's agent label. The memo keeps answers per agent, so a dev
    run naming a model must not replay another model's answers."""
    return f"plexora-harness:{options.capability}" + (f":{options.model}" if options.model else "")


GATING = GatingWorkflow()
CONTRAST = ContrastWorkflow()
QC = QCWorkflow()
WORKFLOWS = {"gating": GATING, "contrast": CONTRAST, "qc": QC}


# -- options ---------------------------------------------------------------------------


@dataclass
class DecisionOptions:
    project: str
    mode: str = "apply"
    capability: str = "vision_judgement"
    model: str | None = None                 # dev route only
    units_per_worker: int = 1
    max_packets_per_worker: int = 8
    context_tokens_per_worker: int = 60_000
    #: The most output one answer may take; None: the packet's task's own cap
    #: (tasks.yaml), which the gateway enforces anyway.
    max_tokens: int | None = None
    declare_run: bool = True
    max_packets: int = 2000
    wait_s: float = 20.0
    #: Keep-alive pings per lane per idle stretch (`KEEP_WARM_AFTER_S`); 0: off.
    #: Three cover a quarter of an hour of waiting; a longer pause lets the
    #: cache lapse rather than pay to hold it.
    keep_warm: int = 3
    start_options: dict = field(default_factory=dict)
    resume_session: str | None = None
    #: The user's free-text note about the sample (`plexora.ai.context`):
    #: interpreted by the cheap text model before the session starts.
    context: str | None = None
    #: Lanes answering the one session at once (gating); None: the session's
    #: own (`lanes` of its start, chosen from the panel).
    parallel_markers: int | None = None
    #: A set-up the project has not finished (a column never confirmed, a
    #: matrix its values leave open): `wait` for the user's answer in the
    #: viewer (a run started there), `fail` saying what is missing (a command
    #: line, with nobody to ask). Never answered by the model. A limit
    #: question (`waiting_for_user`) is waited for under `wait` too
    #: (`_await_answer`); under `fail` the run ends there, kept open.
    on_setup: str = "wait"


@dataclass
class GatingOptions(DecisionOptions):
    markers: list | None = None
    #: Gate every image of this dataset in one session (`scope: dataset`);
    #: `project` is then the image the run is shown on.
    dataset: str | None = None


@dataclass
class QCOptions(DecisionOptions):
    channels: list | None = None
    #: A QC packet's units are candidate regions and checks, several per
    #: channel: four of them share a worker.
    units_per_worker: int = 4


class _Worker:
    def __init__(self, index: int):
        self.index = index
        self.messages: list = []
        self.units: set = set()
        #: The gateway task its packets are (one per worker: a task change is a new model's cache).
        self.task: str | None = None
        self.packets = 0
        self.calls = 0
        self.chars = 0
        self.images = 0
        #: The packet in hand is its units' last (`last_for_units`).
        self.last_hint = False
        #: One packet of a `Workflow.solo_kinds` kind: retired after it.
        self.solo = False
        #: The cached prefix its last call was under (`DecisionRun._cache_key`).
        self.cache_key: str | None = None

    def tokens(self) -> int:
        return int(self.chars / cache_plan.CHARS_PER_TOKEN) + self.images * TOKENS_PER_IMAGE


class _Lane:
    """One reader of the session: its id (None for the session's default
    reader, which keeps a serial run's calls exactly as they were), its
    current rolling worker, and what to tell the scheduler on its first call."""

    def __init__(self, index: int, reader: str | None, worker: _Worker):
        self.index = index
        self.reader = reader
        self.worker = worker
        #: A worker set aside by task when another task's packet came: picked
        #: up again when its task comes back, with its history (and the
        #: provider's cache of it) intact.
        self.parked: dict = {}
        self.on_first_call = None
        #: The last request this lane sent, when it began, and the keep-alive
        #: pings since (`DecisionRun._keep_warm`).
        self.last_request: ModelRequest | None = None
        self.last_call_at = 0.0
        self.last_input_tokens = 0
        #: The last request's newest turn was not written to the cache (its
        #: worker retires after it): only the prefix is worth keeping warm.
        self.last_final = False
        self.pings = 0
        self.warm_off = False


class _Throttle:
    """How many model calls the run's lanes may have out at once: the lane
    count, one fewer each time the gateway or the provider says too many
    calls (a rate-limit retry), and one back after `THROTTLE_RECOVER_AFTER`
    clean calls (additive increase, multiplicative-ish decrease: one lane
    at a time, never below one). A call already out is never cut."""

    def __init__(self, lanes: int):
        self.most = max(1, int(lanes))
        self.limit = self.most
        self.out = 0
        self.clean = 0
        self.lowest = self.most
        self._cond = threading.Condition()

    def acquire(self, halted=lambda: False) -> None:
        with self._cond:
            while self.out >= self.limit:
                if halted():
                    return self._take()
                _work.wait_condition(self._cond, 0.5)
            self._take()

    def _take(self):
        self.out += 1

    def release(self, ok: bool) -> None:
        with self._cond:
            self.out = max(0, self.out - 1)
            if ok:
                self.clean += 1
                if self.clean >= THROTTLE_RECOVER_AFTER and self.limit < self.most:
                    self.limit += 1
                    self.clean = 0
            self._cond.notify_all()

    def slow_down(self) -> bool:
        """A rate-limit retry: one lane fewer. Returns whether it lowered."""
        with self._cond:
            self.clean = 0
            if self.limit <= 1:
                return False
            self.limit -= 1
            self.lowest = min(self.lowest, self.limit)
            return True


class _Pace:
    """Model calls begun per minute by this process's runs, at most
    `limit()`: the gateway allows a device 120 a minute (`AI_CALLS_PER_MIN`,
    every run and lane on it together). Thirty lanes of five-second score
    reviews would ask for several hundred; paced here, a call waits its turn
    instead of being refused, retried and counted again."""

    #: Calls a minute, unless PLEXORA_AI_CALLS_PER_MIN says otherwise: under
    #: the gateway's 120, leaving room for a chat or another app.
    DEFAULT = 100

    def __init__(self, window_s: float = 60.0):
        from collections import deque

        self.window = float(window_s)
        self._began = deque()
        self._cond = threading.Condition()

    def limit(self) -> int:
        import os

        try:
            return max(1, int(os.environ.get("PLEXORA_AI_CALLS_PER_MIN") or self.DEFAULT))
        except ValueError:
            return self.DEFAULT

    def wait(self, halted=lambda: False) -> float:
        """Take a slot for one call; returns the seconds it waited."""
        started = time.monotonic()
        with self._cond:
            while True:
                now = time.monotonic()
                while self._began and now - self._began[0] >= self.window:
                    self._began.popleft()
                if len(self._began) < self.limit() or halted():
                    self._began.append(now)
                    return now - started
                _work.wait_condition(self._cond, min(1.0, self.window - (now - self._began[0])))


#: One pace for every run in the process: the gateway counts the device.
_PACE = _Pace()


#: The engine's strikes before it releases a packet to manual review
#: (`SessionEngine.INVALID_ANSWERS`).
STRIKES_TO_RELEASE = 2


def _refusal(submitted: dict) -> str | None:
    """Why the engine refused an answer it could read but not use -- a label,
    option or square the packet does not hold -- with what it allows, for a
    repair turn; None when it was taken (or refused for another reason, which
    no reply can mend)."""
    if submitted.get("ok"):
        return None
    error = submitted.get("error") or {}
    if error.get("code") != "invalid_input":
        return None
    detail = error.get("detail") if isinstance(error.get("detail"), dict) else {}
    allowed = {k: detail[k] for k in ("allowed", "missing", "unknown") if detail.get(k)}
    return (error.get("message") or "the answer could not be used") + (
        f" ({canonical(allowed)})" if allowed else "")


def _ok(result: dict) -> dict:
    if not result.get("ok"):
        error = result.get("error") or {}
        raise RuntimeError(f"{error.get('code', 'error')}: {error.get('message') or error.get('title') or error}")
    return result["result"]


class Stopped(Exception):
    """Raised by a run's `check` hook: the job running it was cancelled."""


#: session id -> the run answering it, in this process. Two in-app runs on
#: one session (a resume clicked twice, a resume while the run that paused
#: it is still unwinding) would pay for every packet twice and close the
#: shared gateway run under each other.
_ACTIVE_SESSIONS: dict[str, str] = {}
_ACTIVE_LOCK = threading.Lock()


def _claim_session(session_id: str, run_id: str) -> str | None:
    """Claim `session_id` for `run_id`: None when claimed, else the run
    that holds it."""
    with _ACTIVE_LOCK:
        holder = _ACTIVE_SESSIONS.get(session_id)
        if holder is not None and holder != run_id:
            return holder
        _ACTIVE_SESSIONS[session_id] = run_id
        return None


def _release_session(session_id: str | None, run_id: str) -> None:
    with _ACTIVE_LOCK:
        if session_id and _ACTIVE_SESSIONS.get(session_id) == run_id:
            del _ACTIVE_SESSIONS[session_id]


class SetupAbandoned(Exception):
    """The run was stopped while it waited for the user's set-up form: it
    ends `stopped`, nothing started, quoted or asked of a model."""


class StartRefused(Exception):
    """The session would not start -- a column not set, a matrix nobody
    confirmed, no marker with an image channel -- and says why in words meant
    for the user: the run fails with that sentence, not a traceback."""

    def __init__(self, error: dict):
        self.code = error.get("code") or "error"
        self.detail = error.get("detail") if isinstance(error.get("detail"), dict) else {}
        super().__init__(error.get("message") or error.get("title") or self.code)


class DecisionRun:
    """One decision session answered by the harness, start (or resume) to finish."""

    WORKFLOW: Workflow = GATING

    def __init__(self, options: DecisionOptions, *, gateway: GatewayClient, trace: TraceStore | None = None,
                 session=None, on_event=None, run_id: str | None = None, workflow: Workflow | None = None,
                 policy=None, audit=None, link=None, notify=None, check=None):
        self.o = options
        self.wf = workflow or self.WORKFLOW
        self.gateway = gateway
        self.trace = trace or TraceStore()
        self.run_id = run_id or f"air_{uuid.uuid4().hex[:12]}"
        self.on_event = on_event or (lambda event: None)
        self.monitor = cache_plan.CacheMonitor()
        self.system = self.wf.prefix()
        self.prefix_fp = cache_plan.fingerprint(self.system)
        self.prefix_tokens = cache_plan.expected_tokens(self.system)
        self.session_id: str | None = options.resume_session
        self.context_reading: dict | None = None
        self.gateway_run: dict | None = None
        self.parallel = min(self.wf.max_lanes, max(1, int(options.parallel_markers or 1))) if self.wf.parallel else 1
        self.lanes = [_Lane(0, None, _Worker(0))]
        self.workers = 1
        self.seq = 0
        self.packets = 0
        self.invalid = 0
        self.charged = 0
        self.attempts: dict = {}
        self.units = 0
        self.peak_outstanding = 0
        self.reissued = 0
        #: What the session's earlier runs spent and answered, when this one
        #: resumes it (`_count_prior`): the panel shows the session's total.
        self.prior_micro = 0
        self.prior_packets = 0
        # Lanes share the counters above; a refusal in one stops them all.
        self._lock = threading.Lock()
        self._halt: Exception | None = None
        #: Lanes only: how many calls may be out at once (`_Throttle`).
        self._throttle: _Throttle | None = None
        #: task -> Event set once that task's first call has returned: the
        #: cached prefix is written once per task, not once per lane.
        self._warming: dict = {}
        #: task -> when a lane last began a call of it (keep-warm, shared).
        self._task_called: dict = {}
        #: packet id -> {packet_id, kind, task, lane, started}: the calls out now.
        self._in_flight: dict = {}
        # How capabilities are invoked: in-process (the app's job) passes its
        # call's policy, audit, viewer link and notifier, so the session's
        # events reach the open tabs and the receipts are the job's own.
        self.policy, self.audit, self.link, self.notify = policy, audit, link, notify
        self.check = check or (lambda: None)
        if session is None:
            from plexora.agent.session import AgentSession

            session = AgentSession()
        self.session = session

    # -- registry --------------------------------------------------------------

    def _invoke(self, name: str, arguments: dict) -> dict:
        """One capability call, timed into the trace's tool_calls (`source`
        `local`: the harness's own call, not a model's)."""
        from plexora.agent.registry import invoke

        started = time.monotonic()
        result = None
        try:
            result = invoke(self.session, name, arguments, policy=self.policy, audit=self.audit, link=self.link,
                            notify=self.notify)
            return result
        finally:
            try:
                self.trace.tool_call(self.run_id, agent=self.wf.agent, tool=name, capability=name, source="local",
                                     ok=bool((result or {}).get("ok")),
                                     latency_ms=int((time.monotonic() - started) * 1000))
            except Exception:             # noqa: BLE001 -- the trace never breaks a run
                pass

    def _emit(self, event: str, **fields) -> None:
        self.on_event({"event": event, "run_id": self.run_id, "session_id": self.session_id,
                       "workflow": self.wf.name, "project": self.o.project, **fields})

    def usage(self) -> dict:
        """What the run has spent so far, for a progress line; `session_*`
        adds what the session's earlier runs spent (it was resumed), which is
        what the panel shows -- a resume must not read as a fresh start."""
        return {"packets": self.packets, "model_calls": self.seq, "charged_micro": self.charged,
                "charged_credits": round(self.charged / 10_000, 2),
                "session_packets": self.prior_packets + self.packets,
                "session_charged_micro": self.prior_micro + self.charged,
                "session_charged_credits": round((self.prior_micro + self.charged) / 10_000, 2),
                "cache_read_share": round(self.monitor.read_share(), 4), "workers": self.workers,
                "invalid_answers": self.invalid,
                **({"lanes": self.parallel, "in_flight": self.in_flight(),
                    "throttle": self._throttle.limit if self._throttle else self.parallel,
                    "reissued": self.reissued} if self.parallel > 1 else {})}

    def in_flight(self) -> list:
        """The model calls out now, oldest first: what a panel lists."""
        with self._lock:
            held = sorted(self._in_flight.values(), key=lambda e: e["started"])
        now = time.time()
        return [{**e, "elapsed_s": round(now - e["started"], 1)} for e in held]

    def _count_prior(self) -> None:
        """What the session's earlier runs spent and answered: each run's
        settled charge where it finished with one, else its calls' (a run cut
        off by a restart has no summary). Best effort: a count for display."""
        import json

        micro, packets = 0, 0
        try:
            for row in self.trace.runs(limit=1000):
                if row.get("session_id") != self.session_id or row.get("run_id") == self.run_id:
                    continue
                report = self.trace.cache_report(row["run_id"])
                summary = json.loads(row.get("summary_json") or "null") or {}
                micro += int(summary.get("charged_micro") or report.get("charged_micro") or 0)
                packets += int(summary.get("packets") or report.get("packets") or 0)
        except Exception:                 # noqa: BLE001 -- the trace never breaks a run
            log.warning("could not total session %s's earlier runs", self.session_id, exc_info=True)
            return
        self.prior_micro, self.prior_packets = micro, packets

    @property
    def worker(self) -> _Worker:
        """The serial run's worker (lane 0's)."""
        return self.lanes[0].worker

    def _next(self, lane: _Lane | None = None, *, wait_s: float | None = None) -> dict:
        self.check()
        arguments = {"session_id": self.session_id,
                     "wait_s": self.o.wait_s if wait_s is None else wait_s}
        if self.parallel > 1:
            arguments["parallel"] = self.parallel
            if lane is not None and lane.reader:
                arguments["reader"] = lane.reader
        return _ok(self._invoke(self.wf.NEXT, arguments))

    def _park(self, lane: _Lane | None, paused: dict) -> dict:
        """Wait out the user's pause; returns the session's next result once
        it is lifted (or the session was stopped). A cancelled job still
        stops the run (`check`), and a halt in another lane ends this one."""
        self._emit("parked", by=paused.get("by"), usage=self.usage())
        self._release_stagger(lane)
        while True:
            self.check()
            if self._halt is not None:
                raise self._halt
            _work.wait(PARK_POLL_S)
            self._keep_warm(lane)
            result = self._next(lane, wait_s=0)
            if result.get("state") != "paused" or result.get("by") == "agent":
                return result

    def _await_answer(self, lane: _Lane | None, result: dict) -> dict:
        """Wait for the user's answer to the session's limit questions -- a
        run from the viewer (`on_setup` `wait`), which shows them as a
        Continue / Stop card -- and return the session's next result once
        one is answered (or it was stopped). Ended there instead, the run
        left the answer nobody to read: LSP35766A (2026-12-01) ended at
        23:06 with six markers asked, and the user's six "continue" at
        00:00 changed nothing. A cancelled job or a halt in another lane
        still ends the wait; a run on a command line ends as before."""
        self._emit("waiting_for_user", requests=result.get("requests"), usage=self.usage())
        self._release_stagger(lane)
        while result.get("state") == "waiting_for_user":
            self.check()
            if self._halt is not None:
                raise self._halt
            _work.wait(PARK_POLL_S)
            self._keep_warm(lane)
            result = self._next(lane, wait_s=0)
        return result

    def _ping_affordable(self) -> bool:
        """Whether a keep-warm ping may spend one of the declared run's calls
        (`KEEP_WARM_ENVELOPE_SHARE`, `KEEP_WARM_RESERVE`). A run the gateway
        has not yet said the envelope of, or an undeclared one, has none to
        spend."""
        run = self.gateway_run or {}
        envelope = int(run.get("envelope_calls") or 0)
        if envelope <= 0:
            return True
        pings = getattr(self, "keep_warm_pings", 0)
        left = envelope - int(run.get("calls") or 0)
        return pings < max(1, int(envelope * KEEP_WARM_ENVELOPE_SHARE)) \
            and left > max(2, int(envelope * KEEP_WARM_RESERVE))

    @staticmethod
    def _release_stagger(lane: _Lane) -> None:
        """A lane with nothing to call cannot warm the cache the other lanes
        were held for (`Scheduler.stagger_first`): they start now. Each task's
        first call still goes alone (`_await_warm`), so the prefix is written
        once all the same. Held, a resumed QC run whose lane 0 was told `busy`
        -- every candidate left waiting on packets the paused run's lane13,
        lane17 and lane23 held -- never started those lanes, and stood still
        (LSP35766A, 2026-12-01)."""
        if lane is not None and lane.on_first_call is not None:
            warm, lane.on_first_call = lane.on_first_call, None
            warm()

    def _keep_warm(self, lane: _Lane) -> bool:
        """While the run waits, keep the lane's cached prompt alive: once
        `KEEP_WARM_AFTER_S` have passed since its last call began (and the
        entry has not yet expired), its last request goes out again with
        `max_tokens` 1 -- the same bytes, so the provider reads it from cache
        and restarts the entry's five minutes. The gateway refuses
        `max_tokens` 0, and so does a structured-output request, so one token
        is the smallest ping. At most `keep_warm` pings per idle stretch; a
        refusal, or a ping that had to write, ends pinging for the lane.

        When the last request's worker retired after it (a solo packet, a
        unit's last look), its history is read by nothing again: the ping is
        the prefix alone, with the same answer schema (a different one is
        another cache entry), and the same task's call on any lane since
        has already kept that warm. Returns whether a ping went out."""
        request = lane.last_request
        if request is None or lane.warm_off or self.o.keep_warm <= 0 \
                or lane.pings >= self.o.keep_warm or lane.last_input_tokens < KEEP_WARM_MIN_TOKENS:
            return False
        idle = time.monotonic() - lane.last_call_at
        if idle < KEEP_WARM_AFTER_S or idle >= CACHE_TTL_S:
            return False
        if not self._ping_affordable():
            return False
        with self._lock:
            # A task no lane has called yet has no warm entry to share. (Not 0.0: a
            # runner booted minutes ago has a monotonic clock below KEEP_WARM_AFTER_S.)
            called = self._task_called.get(request.task)
            shared = math.inf if called is None else time.monotonic() - called
        if lane.last_final:
            if shared < KEEP_WARM_AFTER_S or self.prefix_tokens < KEEP_WARM_MIN_TOKENS:
                return False
            request = replace(request, messages=[{"role": "user", "content": [text_block(KEEP_WARM_TEXT)]}])
        elif self.parallel > 1 and shared < KEEP_WARM_AFTER_S \
                and lane.last_input_tokens - self.prefix_tokens < KEEP_WARM_MIN_TOKENS:
            # Another lane began a call of this task since, so the shared
            # prefix's entry is fresh; this lane's own history beyond it is
            # too short to be worth a ping of its own.
            return False
        lane.pings += 1
        lane.last_call_at = time.monotonic()
        with self._lock:
            self._task_called[request.task] = lane.last_call_at
        _PACE.wait()
        ping = replace(request, max_tokens=1,
                       context={**(request.context or {}), "workflow": "keep_warm"})
        with self._lock:
            n = self.keep_warm_pings = getattr(self, "keep_warm_pings", 0) + 1
        try:
            response = self.gateway.messages(ping, idempotency_key=f"{self.run_id}.keep_warm.{n}")
        except GatewayError as exc:
            lane.warm_off = True
            log.info("%s run %s: keep-warm ping refused (%s); no more pings on this lane",
                     self.wf.name, self.run_id, exc)
            return False
        usage = response.usage
        total = (usage.input_uncached or 0) + (usage.cache_read or 0) + (usage.cache_write or 0)
        if not total or (usage.cache_read or 0) < KEEP_WARM_HIT_SHARE * total:
            lane.warm_off = True
        with self._lock:
            self.charged += response.charged_micro
            if response.run:
                # The ping counted against the run's calls: keep the count fresh.
                self.gateway_run = {**(self.gateway_run or {}), **response.run}
            self.seq += 1
            seq = self.seq
        self.trace.call(self.run_id, worker=lane.worker.index, seq=seq, packet_id=None,
                        kind="keep_warm", capability=self.o.capability, prefix_fp=self.prefix_fp,
                        task=request.task, model=response.model, provider=response.provider,
                        verdict="keep_warm", input_uncached=usage.input_uncached,
                        cache_read=usage.cache_read, cache_write=usage.cache_write,
                        output_tokens=usage.output_tokens, price_micro=response.price_micro,
                        charged_micro=response.charged_micro, cost_micro=response.cost_micro,
                        gateway_request_id=response.gateway_request_id,
                        latency_ms=response.latency_ms, valid=True, attempts=response.attempts,
                        problem=None)
        self._emit("keep_warm", lane=lane.index, idle_s=round(idle), cache_read=usage.cache_read,
                   cache_write=usage.cache_write)
        return True

    # -- the loop ----------------------------------------------------------------

    def run(self) -> dict:
        from plexora.agent import registry

        registry.discover(list(self.wf.plugins))
        holder = _claim_session(self.session_id, self.run_id) if self.session_id else None
        # A refused resume's row does not name the session: `_open_gateway_run`
        # reads the newest row of a session as the one that paused it.
        try:
            self.trace.start_run(self.run_id, self.wf.name, project=self.o.project,
                                 capability=self.o.capability,
                                 billing="dev" if self.gateway.dev else "credits",
                                 session_id=None if holder else self.session_id)
        except BaseException:
            _release_session(self.session_id, self.run_id)
            raise
        status, reason = "failed", None
        try:
            if holder is not None:
                raise StartRefused({"code": "session_busy", "message":
                                    f"Session {self.session_id} is already being answered by "
                                    f"run {holder}; wait for it to stop before resuming."})
            result = self._start()
            if not _work.threaded():
                # The browser build runs one thing at a time: lanes would only queue.
                self.parallel = 1
            if self.parallel > 1:
                status, reason = self._run_lanes(result)
            else:
                status, reason = self._loop(result)
        except GatewayError as exc:
            status, reason = ("paused", exc.code) if exc.code in PAUSE_CODES else ("failed", exc.code)
            self._pause(reason, error=exc)
        except (ContextRefused, StartRefused) as exc:
            status, reason = "failed", str(exc)
        except SetupAbandoned as exc:
            status, reason = "stopped", str(exc)
        except Stopped as exc:
            status, reason = "paused", str(exc) or "cancelled"
            self._pause(reason)
        except Exception as exc:          # noqa: BLE001 -- the run record must say why
            if type(exc).__name__ == "JobCancelled":
                status, reason = "paused", "cancelled"
                self._pause(reason)
            else:
                log.exception("%s run %s failed", self.wf.name, self.run_id)
                reason = f"{type(exc).__name__}: {exc}"
        finally:
            summary = self._finish(status, reason)
            _release_session(self.session_id, self.run_id)
        return summary

    def _start(self) -> dict:
        if self.session_id:
            # Resuming is the user's ask to go on: a pause the harness put on
            # the session (for credit) is lifted before the next packet.
            self._invoke(self.wf.STATUS, {"session_id": self.session_id, "pause": False})
            self._count_prior()
            if self.wf.parallel and not self.o.parallel_markers:
                lanes = self.wf.resume_lanes(self)
                if lanes:
                    self.parallel = min(self.wf.max_lanes, max(1, int(lanes)))
            if self.o.declare_run:
                self.gateway_run = self._open_gateway_run()
                if self.gateway_run is None and getattr(self, "spent_run", None):
                    self._declare_resume()
            self._emit("resumed", run=(self.gateway_run or {}).get("run_id"), usage=self.usage())
            return self._next(self.lanes[0])
        # What is the user's or the values' to say comes first, before any
        # model is called -- the note's interpreter, the matrix reader and the
        # packets all wait for it (`_collect_setup`).
        chosen = self._collect_setup()
        # The caller's extras (checks, strictness) first: what the harness
        # itself sets -- the project, the mode, `reading`/`known_guide` the
        # cached prefix is built on, the agent label the memo is keyed by --
        # is never overridden by them.
        arguments = {**self.o.start_options, **self.wf.start_arguments(self.o),
                     **self._context_arguments()}
        if chosen and not arguments.get("expression"):
            arguments["expression"] = chosen     # recorded on the session as the model's reading
        answer = self._invoke(self.wf.START, arguments)
        if not answer.get("ok"):
            raise StartRefused(answer.get("error") or {})
        started = answer["result"]
        self.session_id = started["session_id"]
        _claim_session(self.session_id, self.run_id)    # new: nobody else can hold it
        self.trace.update_run(self.run_id, session_id=self.session_id)
        if started.get("state") == "needs_setup" and started.get("setup"):
            # Nothing is planned until the user has finished the set-up form,
            # so there is nothing to quote yet: the quote is the plan's.
            first = self._await_setup(self.lanes[0], started)
            if first.get("state") in ("stopped", "paused", "cancelled", "failed"):
                return first
            planned = _ok(self._invoke(self.wf.STATUS, {"session_id": self.session_id,
                                                        "detail": "full"}))
            started = {**started, "n_units": planned.get("n_units"), "channels": planned.get("channels")}
        else:
            first = None
        self.units = self.wf.units_started(started, self.o)
        if self.wf.parallel and not self.o.parallel_markers and started.get("lanes"):
            self.parallel = min(self.wf.max_lanes, max(1, int(started["lanes"])))
        self._emit("started", units=self.units, unit_noun=self.wf.unit_noun)
        if self.context_reading:
            self._emit("context", **self.context_reading)
        if self.o.declare_run:
            self.gateway_run = self.gateway.start_run(self.wf.feature, self.units, self.session_id)
            self.trace.update_run(self.run_id, gateway_run_id=self.gateway_run.get("run_id"))
            self._emit("quoted", quote_credits=self.gateway_run.get("quote_credits"),
                       run=self.gateway_run.get("run_id"))
        if first is not None:
            return first
        if started.get("packet") is not None:
            return {"state": started.get("state", "decision"), "packet": started["packet"],
                    "_images": started.get("_images") or []}
        return self._next()

    def _await_setup(self, lane: _Lane | None, result: dict) -> dict:
        """Wait for the user to finish the viewer's set-up form (a session
        started with `setup: wait`); returns the session's next result once
        it has (or it was stopped). The form is the user's: no model is asked
        in their place -- on 2026-10-15 one answered "X, log1p off" while the
        form was still open, and the user's answer then switched the matrix
        under the running session. A cancelled job ends the wait (`check`)."""
        setup = result.get("setup") or {}
        self._emit("waiting_for_setup", setup=setup, message=result.get("note")
                   or ", ".join(setup.get("labels") or ()))
        while result.get("state") == "needs_setup":
            self.check()
            if self._halt is not None:
                raise self._halt
            _work.wait(SETUP_POLL_S)
            result = self._next(lane, wait_s=0)
        self._emit("setup_done")
        return result

    def _collect_setup(self) -> dict | None:
        """Collect what a session needs that is the user's or the values' to
        say -- which column is what, which matrix, whether to log1p it --
        before any model is called. On 2026-10-15 a run went on while the
        viewer's set-up form was still open: a model answered the matrix for
        the user, and the user's own answer then switched it under the run.

        Deterministic first (`capabilities_session.prepare`, the function the
        session's start uses): the matrix settled where its values settle it,
        then what the set-up form would still ask. A matrix whose values are
        readable but unclear, when it is all that is left, is read by a model
        (`_read_expression`) -- the one call this makes. Anything still open:
        a run from the viewer waits, the launching tab opening the form
        (`ai_setup`); one on a command line fails saying what is missing and
        how to supply it. No session is started, nothing quoted, until then.
        Returns the model's reading when one settled the matrix, else None."""
        if not self.wf.collects_setup:
            return None
        from plexora.ai.harness import expression as reader
        from plexora.plugins.gating import capabilities_session as setup

        call = self._setup_call()
        choice = self.o.start_options.get("expression")
        read = False
        while True:
            self._still_wanted()
            try:
                state = setup.prepare(call, self.o.project, choice, setup=self.o.on_setup,
                                      purpose=self.wf.purpose)
            except Exception as exc:      # noqa: BLE001 -- a refusal the user reads
                error = getattr(exc, "code", None)
                if not error:
                    raise
                raise StartRefused({"code": error, "message": getattr(exc, "message", str(exc)),
                                    "detail": getattr(exc, "detail", None)}) from None
            needs = state["needs"]
            if not needs:
                return choice if read else None
            if needs["keys"] == ["features"] and not read and reader.worth_asking(state["expression"]):
                read = True
                reading = self._read_expression(state["expression"])
                if reading.choice:
                    choice = reading.choice
                    continue
            if self.o.on_setup != "wait":
                refusal = (setup._setup_refusal(needs, "fail") if needs.get("missing")
                           else setup._matrix_refusal(state["expression"]))
                raise StartRefused({"code": refusal.code, "message": refusal.message,
                                    "detail": refusal.detail})
            self._wait_for_form(setup, needs)

    def _wait_for_form(self, setup, needs: dict) -> None:
        """Wait for the user to finish the viewer's set-up form: the
        launching tab opens it (`ai_setup`), and nothing else happens until
        the project has every answer. A stop (the form closed, the job
        cancelled) ends the run before anything started."""
        told = 0.0
        while setup.setup_needs(self.session, setup.setup_images(
                self.session, [self.o.project], self.wf.purpose)):
            # Said again now and then: the launching tab may not have put its
            # card up yet when the run first says it (the job starts at once).
            if time.monotonic() - told >= SETUP_REMIND_S:
                self._emit("waiting_for_setup", setup=needs, message=setup._setup_message(needs))
                told = time.monotonic()
            self._still_wanted()
            _work.wait(SETUP_POLL_S)
        self._emit("setup_done")

    def _still_wanted(self) -> None:
        """`check`, with a stop while the set-up is collected said as what it is."""
        try:
            self.check()
        except Exception as exc:
            if isinstance(exc, Stopped) or type(exc).__name__ == "JobCancelled":
                raise SetupAbandoned("the set-up was not finished, so nothing was started") from None
            raise

    def _setup_call(self):
        """What `capabilities_session.prepare` acts through: this run's
        session, policy, audit, viewer link and notifier, its writes
        receipted under the run (`<run_id>.setup`)."""
        from types import SimpleNamespace

        return SimpleNamespace(session=self.session, policy=self.policy, audit=self.audit, link=self.link,
                               notify=self.notify, operation_id=f"{self.run_id}.setup")

    def _read_expression(self, inspected: dict):
        """A matrix the values leave unclear, read by a model from its
        numbers (`plexora.ai.harness.expression`); the reading is applied
        only through `prepare`, which checks it against the values again."""
        from plexora.ai.harness import expression as reader

        self._still_wanted()
        reading, response = reader.read(inspected, gateway=self.gateway, feature=self.wf.feature,
                                        idempotency_key=f"{self.run_id}.expression")
        usage = response.usage if response is not None else Usage()
        with self._lock:
            if response is not None:
                self.charged += response.charged_micro
            self.seq += 1
            seq = self.seq
        self.trace.call(self.run_id, worker=-1, seq=seq, packet_id="expression", kind="expression_setup",
                        capability=reader.CAPABILITY, verdict="n/a",
                        task=tasks.task_for(self.wf.feature, "expression_setup"),
                        model=getattr(response, "model", None), provider=getattr(response, "provider", None),
                        input_uncached=usage.input_uncached, cache_read=usage.cache_read,
                        cache_write=usage.cache_write, output_tokens=usage.output_tokens,
                        price_micro=getattr(response, "price_micro", 0),
                        charged_micro=getattr(response, "charged_micro", 0),
                        cost_micro=getattr(response, "cost_micro", None),
                        gateway_request_id=getattr(response, "gateway_request_id", None),
                        latency_ms=getattr(response, "latency_ms", 0), valid=reading.choice is not None,
                        attempts=getattr(response, "attempts", None), problem=reading.problem)
        self._emit("expression", verdict=reading.verdict, why=reading.why, problem=reading.problem)
        return reading

    def _context_arguments(self) -> dict:
        """The user's note, interpreted by the gateway's cheap text class and
        settled against the panel (`plexora.ai.context`). No note, no call;
        a picked unit list (`markers=`) is the user's own and wins."""
        from plexora.ai import context

        text = context.clean(self.o.context)
        if not text:
            return {}
        try:
            terms = self.wf.context_terms(self._invoke, self.o)
        except Exception:                 # noqa: BLE001 -- the note is still read, unanchored
            log.warning("%s run %s: the panel could not be read for the note", self.wf.name, self.run_id)
            terms = []
        if terms is None:
            return {}
        self.check()
        interpretation, response = context.interpret(
            text, terms, gateway=self.gateway, feature=self.wf.feature,
            idempotency_key=f"{self.run_id}.context", unit_noun=self.wf.unit_noun)
        # A row even when the call failed: a note passed on unread must show
        # in the trace, with why (2026-10-03: every note was, and nothing said so).
        usage = response.usage if response is not None else Usage()
        with self._lock:
            if response is not None:
                self.charged += response.charged_micro
            self.seq += 1
            seq = self.seq
        self.trace.call(self.run_id, worker=-1, seq=seq, packet_id="context", kind="context",
                        capability=context.CAPABILITY, verdict="n/a", task=tasks.task_for(self.wf.feature, "context"),
                        model=getattr(response, "model", None), provider=getattr(response, "provider", None),
                        input_uncached=usage.input_uncached, cache_read=usage.cache_read,
                        cache_write=usage.cache_write, output_tokens=usage.output_tokens,
                        price_micro=getattr(response, "price_micro", 0),
                        charged_micro=getattr(response, "charged_micro", 0),
                        cost_micro=getattr(response, "cost_micro", None),
                        gateway_request_id=getattr(response, "gateway_request_id", None),
                        latency_ms=getattr(response, "latency_ms", 0), valid=interpretation.source == "model",
                        attempts=getattr(response, "attempts", None), problem=interpretation.problem)
        if interpretation.problem:
            log.warning("%s run %s: the note was passed on unread (%s)", self.wf.name, self.run_id,
                        interpretation.problem)
        arguments = self.wf.context_arguments(interpretation, terms)
        if self.wf.selected(self.o):
            arguments.pop(self.wf.unit_noun + "s", None)
        # Told once the session exists (the tabs listen on its channel).
        self.context_reading = {"interpretation": interpretation.as_dict(),
                                "units": len(arguments.get(self.wf.unit_noun + "s") or terms),
                                **({"problem": interpretation.problem} if interpretation.problem else {})}
        return arguments

    def _open_gateway_run(self) -> dict | None:
        """The gateway run a paused session was declared under, when the run
        that paused it left it open and it can still take calls: a resume is
        the same quote, not a second one. A run cut off by a restart (its row
        still `running`, its job gone) left its gateway run open too.

        One that cannot take another call -- its calls spent, closed, or out
        of time -- is closed here, so what it still held comes back to the
        wallet, and `self.spent_run` names it: the resume is then quoted
        afresh (`_start`). Reattached, a resume after `run_envelope_exceeded`
        was refused at its first call, and held its quote for hours. None when
        there is none (the resume then runs undeclared, metered per call)."""
        for row in self.trace.runs(limit=200):
            if row["run_id"] == self.run_id or row.get("session_id") != self.session_id:
                continue
            run_id = row.get("gateway_run_id")
            if run_id and (row.get("status") in KEPT_OPEN or self._cut_off(row)):
                if self._gateway_run_usable(run_id, row):
                    self.trace.update_run(self.run_id, gateway_run_id=run_id)
                    return {"run_id": run_id}
                try:
                    self.gateway.finish_run(run_id)
                except GatewayError as exc:
                    log.info("could not close spent gateway run %s: %s", run_id, exc)
                self.spent_run = run_id
            break
        return None

    def _declare_resume(self) -> None:
        """Quote a resume whose paused run's gateway run is spent
        (`_open_gateway_run`): a new gateway run for the session's units, as a
        start declares one, so the rest is quoted and capped like the start
        was. The user pressed Resume on a run paused for it. A session that
        cannot say its units is resumed undeclared, as before."""
        try:
            state = _ok(self._invoke(self.wf.STATUS, {"session_id": self.session_id,
                                                      "detail": "full"}))
        except Exception:                 # noqa: BLE001 -- undeclared then
            return
        self.units = self.wf.resume_units(state, self.o)
        self.gateway_run = self.gateway.start_run(self.wf.feature, self.units, self.session_id)
        self.trace.update_run(self.run_id, gateway_run_id=self.gateway_run.get("run_id"))
        self._emit("quoted", quote_credits=self.gateway_run.get("quote_credits"),
                   run=self.gateway_run.get("run_id"), replaces=self.spent_run)

    @staticmethod
    def _cut_off(row: dict) -> bool:
        """A row left `running` by a run whose job is no longer running (the
        server that ran it restarted)."""
        if row.get("status") != "running":
            return False
        from plexora.agent import jobs

        job = jobs.store().get("job_" + str(row["run_id"]).removeprefix("air_"))
        return job is None or job.get("status") not in ("queued", "running")

    def _gateway_run_usable(self, run_id: str, row: dict) -> bool:
        """Whether the gateway run can take another call: open, not expired,
        calls left. Asked of the gateway; when it cannot say, the reasons the
        session's runs on it paused do (a spent envelope or a closed run is
        not reused) -- a run cut off by a restart left none of its own, and
        the run before it may have paused on the very envelope it was
        reattached to."""
        import json

        try:
            run = self.gateway.json("GET", f"/v1/ai/runs/{run_id}")
        except Exception as exc:          # noqa: BLE001 -- the row's own reason then
            log.info("could not read gateway run %s: %s", run_id, exc)
            run = None
        if isinstance(run, dict) and run.get("status") is not None:
            calls, envelope = run.get("calls"), run.get("envelope_calls")
            expires = run.get("expires_at")
            return run.get("status") == "open" \
                and (expires is None or float(expires) > time.time() + 60) \
                and (envelope is None or int(calls or 0) < int(envelope))
        for other in [row, *self.trace.runs(limit=200)]:
            if other.get("gateway_run_id") != run_id or other.get("session_id") != self.session_id:
                continue
            reason = (json.loads(other.get("summary_json") or "null") or {}).get("reason")
            if reason in SPENT_RUN_CODES:
                return False
        return True

    def _loop(self, result: dict, lane: _Lane | None = None) -> tuple[str, str | None]:
        lane = lane or self.lanes[0]
        while True:
            if self._halt is not None:
                raise self._halt
            state = result.get("state")
            if state == "needs_setup":
                # Which values to gate, which column is what: the user's to
                # say, in the viewer's set-up form -- never this run's model
                # (`_await_setup`). With nobody to ask, the run ends saying what.
                if self.o.on_setup != "wait":
                    return "failed", self._setup_reason(result)
                result = self._await_setup(lane, result)
                continue
            if state == "decision":
                if self.packets >= self.o.max_packets:
                    return "failed", "max_packets"
                result = self._decide(result, lane)
                continue
            if state == "bulk_running":
                self._emit("bulk_running", progress=result.get("progress"))
                self._release_stagger(lane)
                self._keep_warm(lane)
                result = self._next(lane)
                continue
            if state == "busy":
                # What is left waits on another lane's answer -- on a resume,
                # maybe one of the lanes not yet started (`_release_stagger`).
                self._release_stagger(lane)
                self._keep_warm(lane)
                result = self._next(lane)
                continue
            if state == "decided":
                return "done", None
            if state in FINISHED:
                return ("done" if state == "done" else state), None
            if state == "waiting_for_user":
                if self.o.on_setup == "wait":
                    result = self._await_answer(lane, result)
                    continue
                self._emit("waiting_for_user", requests=result.get("requests"))
                return "waiting_for_user", "the session needs a person's answer"
            if state == "paused" and result.get("by") != "agent":
                # The user's pause: wait for it here, the run stays open.
                result = self._park(lane, result)
                continue
            if state in ("paused", "stopped"):
                return state, result.get("reason") or result.get("note") or state
            return "failed", f"unexpected state {state!r}"

    @staticmethod
    def _setup_reason(result: dict) -> str:
        """Why a run that cannot wait for the set-up form ended, and what to do."""
        if result.get("note"):
            return str(result["note"])
        packet = result.get("packet") or {}
        if packet.get("kind") == "expression_setup":
            evidence = packet.get("evidence") or {}
            why = (evidence.get("recommendation") or {}).get("why") or "the values do not settle it"
            return (f"which expression values to gate is not confirmed ({why}); name them with "
                    "--matrix <X|layer:NAME> --log1p <on|off>, or confirm them in the viewer")
        return "the session is waiting for a set-up only the user can answer, in the viewer"

    def _run_lanes(self, first: dict) -> tuple[str, str | None]:
        """`parallel_markers` lanes on the one session, through the
        orchestrator's scheduler: lane 0 (the session's default reader) takes
        the packet the start returned; the rest start once its first call
        has written the cached prefix."""
        from spatialagents.orchestrator import Scheduler, TaskGraph

        for index in range(1, self.parallel):
            with self._lock:
                worker = _Worker(self.workers)
                self.workers += 1
            self.lanes.append(_Lane(index, f"lane{index}", worker))
        outcomes: dict = {}
        self._throttle = _Throttle(self.parallel)

        def body(lane):
            def task(ctx):
                lane.on_first_call = ctx.warm
                try:
                    result = first if lane.index == 0 else self._next(lane)
                    outcomes[lane.index] = self._loop(result, lane)
                except Exception as exc:
                    # A job cancel too: the scheduler would record it as a
                    # failed task, and the run would end `failed` unpaused
                    # where a serial run pauses.
                    if isinstance(exc, (GatewayError, Stopped)) or type(exc).__name__ == "JobCancelled":
                        with self._lock:
                            self._halt = self._halt or exc
                    raise
                return outcomes[lane.index]
            return task

        graph = TaskGraph()
        for lane in self.lanes:
            graph.add(f"lane:{lane.index}", body(lane), label=lane.reader or "main")
        result = Scheduler(graph, max_parallel=self.parallel, stagger_first=True).run()
        if self._halt is not None:
            raise self._halt
        failed = [t for t in result["tasks"].values() if t["state"] == "failed"]
        if failed:
            return "failed", failed[0]["error"]
        states = [outcomes[i] for i in sorted(outcomes)]
        for wanted in ("failed", "paused", "stopped", "waiting_for_user"):
            for status, reason in states:
                if status == wanted:
                    return status, reason
        return (states[0] if states else ("failed", "no lane ran"))

    # -- one packet ----------------------------------------------------------------

    def _rotate_if_due(self, packet: dict, lane: _Lane) -> None:
        """Another task's packet goes to that task's own worker (parked, or
        fresh): tasks may be served by different models, and a model reads
        nothing of another's cache -- carrying the history over only re-writes
        it at full price (2026-10-03: a Sonnet worker's 22k tokens re-written
        for one Opus packet). A worker full by packets, context or units is
        replaced. A packet of a solo kind (`Workflow.solo_kinds`) gets a
        worker of its own, retired after it; the worker it displaced waits,
        parked by its task, for that task's next packet."""
        task = self.task_of(packet)
        solo = packet.get("kind") in self.wf.solo_kinds
        if lane.worker.solo and lane.worker.packets > 0:
            waiting = None if solo else lane.parked.pop(task, None)
            if waiting is not None:
                lane.worker = waiting
            else:
                self._fresh_worker(lane)
        elif solo and lane.worker.packets > 0:
            lane.parked[lane.worker.task] = lane.worker
            self._fresh_worker(lane)
        if solo:
            lane.worker.solo = True
            return
        if lane.worker.packets > 0 and lane.worker.task != task:
            # Another task: this worker waits for its own task to come back
            # (QC interleaves audit, score reviews and confirms), and the
            # task's own worker, if one waits, goes on where it stopped.
            lane.parked[lane.worker.task] = lane.worker
            waiting = lane.parked.pop(task, None)
            if waiting is not None:
                lane.worker = waiting
            else:
                with self._lock:
                    lane.worker = _Worker(self.workers)
                    self.workers += 1
                self._emit("worker", worker=lane.worker.index)
        w = lane.worker
        units = self.wf.units_of(packet)
        due = w.packets >= self.o.max_packets_per_worker or w.tokens() >= self.o.context_tokens_per_worker or (
            w.units and not units <= w.units and len(w.units) >= self.o.units_per_worker)
        if due:
            with self._lock:
                lane.worker = _Worker(self.workers)
                self.workers += 1
            self._emit("worker", worker=lane.worker.index)

    def _fresh_worker(self, lane: _Lane) -> None:
        with self._lock:
            lane.worker = _Worker(self.workers)
            self.workers += 1
        self._emit("worker", worker=lane.worker.index)

    def _content(self, packet: dict, images: list) -> list:
        # The prefix's guide leaves out `answer_schemas` (`prefix._harness_guide`):
        # every call carries its own schema. A packet naming that entry (QC's
        # `allowed` classes, say) is pointed at the call's schema instead.
        shown = {k: _own_schema(v) for k, v in packet.items() if k not in HIDDEN}
        blocks = []
        for item in images:
            data, fmt = (item.get("data"), item.get("format", "png")) if isinstance(item, dict) else (item, "png")
            if data:
                blocks.append(image_block(data, fmt))
        text = canonical(shown)
        kind = packet.get("kind", "")
        if self.wf.schema_for(kind, self.task_of(packet), packet) is None:
            # Refused by the provider: asked in words, with the schema itself.
            words = schema.in_words_for(kind, self.wf.name, packet)
            if words is not None:
                text += "\n" + schema.IN_WORDS + canonical(words)
        blocks.append(text_block(text))
        return blocks

    def task_of(self, packet: dict) -> str | None:
        """The gateway task this packet is (plexora/ai/tasks.py): a QC score review by the check it reviews."""
        check = packet.get("check") or (packet.get("evidence") or {}).get("check")
        return tasks.task_for(self.wf.feature, packet.get("kind", ""), check=check)

    def _max_tokens(self, packet: dict) -> int:
        if self.o.max_tokens:
            return int(self.o.max_tokens)
        task = tasks.tasks().get(self.task_of(packet) or "")
        return task.max_tokens if task is not None else DEFAULT_MAX_TOKENS

    def _last_in_worker(self, w: _Worker) -> bool:
        """Whether this worker is certainly retired after the packet in hand
        (full by packets or context): its newest turn is then never read
        again, so it is not written to the cache. A rotation by unit or task
        cannot be known before the next packet arrives."""
        return w.solo or w.packets + 1 >= self.o.max_packets_per_worker \
            or w.tokens() >= self.o.context_tokens_per_worker or (w.last_hint and self.o.units_per_worker <= 1)

    def _cache_key(self, output_schema) -> str:
        """The prefix as the provider caches it: the system prompt under one
        answer schema (its format prompt sits ahead of the system prompt), so
        a kind's first call under its schema is cold, not a miss."""
        if output_schema is None:
            return self.prefix_fp
        return cache_plan.fingerprint([*self.system, {"output_schema": output_schema}])

    def _call(self, packet: dict, messages: list, lane: _Lane):
        self.check()
        kind = packet.get("kind", "")
        task = self.task_of(packet)
        pid = packet.get("packet_id", "pk")
        with self._lock:
            n = self.attempts[pid] = self.attempts.get(pid, 0) + 1
        context = {"feature": self.wf.feature, "agent": self.wf.agent, "workflow": self.wf.workflow,
                   "session_id": self.session_id, "attempt": min(n, 99)}
        if self.gateway_run:
            context["run_id"] = self.gateway_run["run_id"]
        final = self._last_in_worker(lane.worker)
        request = ModelRequest(capability=self.o.capability, system=self.system,
                               messages=with_breakpoints(messages, final=final),
                               max_tokens=self._max_tokens(packet),
                               output_schema=self.wf.schema_for(kind, task, packet),
                               context=context, model=self.o.model, task=task)

        key = self._cache_key(request.output_schema)
        warmer = self._await_warm(task, key, lane)

        def on_retry(attempt, exc):
            slowed = exc.code in RATE_CODES and self._throttle is not None and self._throttle.slow_down()
            self._emit("retry", packet_id=pid, attempt=attempt, code=exc.code,
                       retry_after=exc.retry_after, message=str(exc)[:200],
                       **({"throttle": self._throttle.limit} if slowed else {}))

        if self._throttle is not None:
            self._throttle.acquire(halted=lambda: self._halt is not None)
        _PACE.wait(halted=lambda: self._halt is not None)
        lane.last_request, lane.last_call_at, lane.pings = request, time.monotonic(), 0
        lane.last_final = final
        with self._lock:
            self._task_called[task] = time.monotonic()
            self._in_flight[pid] = {"packet_id": pid, "kind": kind, "task": task,
                                    "lane": lane.index, "started": time.time()}
        ok = False
        try:
            response = self._send(request, pid, n, on_retry,
                                  on_first=warmer.set if warmer is not None else None)
            ok = True
        except _Runaway as exc:
            # Cut off: the gateway settles what was streamed (it is on the
            # account, not in this trace), and the answer is graded invalid.
            log.warning("%s run %s: the answer to %s %s; cut off after %d characters (it began %r, "
                        "ended %r)", self.wf.name, self.run_id, pid, exc, len(exc.text),
                        exc.text[:200], exc.text[-200:])
            response = ModelResponse(text=exc.text.rstrip(),
                                     stop_reason="runaway" if exc.why == "blank" else "runaway_long",
                                     usage=Usage())
        finally:
            with self._lock:
                self._in_flight.pop(pid, None)
            if self._throttle is not None:
                self._throttle.release(ok)
            if warmer is not None:
                warmer.set()
            if lane.on_first_call is not None:
                # The prefix is in the provider's cache now (or the call
                # failed): the scheduler may start the other lanes.
                lane.on_first_call()
                lane.on_first_call = None
        warm = lane.worker.calls > 0
        lane.worker.calls += 1
        lane.worker.cache_key = key
        usage = response.usage
        lane.last_input_tokens = int((usage.input_uncached or 0) + (usage.cache_read or 0)
                                     + (usage.cache_write or 0))
        with self._lock:
            # A warm worker's first call under another schema (a task asking
            # two kinds) is that schema's first: cold, as a new worker's is.
            verdict = self.monitor.observe(key, self.prefix_tokens, response.usage,
                                           warm=warm and bool(self.monitor.seen.get(key)))
            self.charged += response.charged_micro
            if response.run:
                self.gateway_run = {**(self.gateway_run or {}), **response.run}
            self.seq += 1
            seq = self.seq
        return response, verdict, seq

    def _stop_requested(self) -> bool:
        """Whether the user stopped this run's session in the viewer (its
        control file): a reply still streaming is then cut (`_Cut`). Never
        raises: a control that cannot be read stops nothing."""
        if not self.session_id:
            return False
        try:
            from plexora.agent.sessions.store import SessionStore

            kind = "gating" if self.wf.name == "contrast" else self.wf.name
            return bool(SessionStore(kind).control(self.session_id).get("stopped"))
        except Exception:                 # noqa: BLE001 -- a look, not a decision
            return False

    def _await_warm(self, task, key: str, lane: _Lane):
        """Several lanes: the first call of each task under each answer schema
        (`key`, `_cache_key`: the provider caches a prefix per schema, and a
        task's kinds or forms may ask several) goes alone, so the provider
        writes the cached prefix (identity + skill + guide) once, and the
        lanes about to start it read it. Returns the Event this lane sets when
        its call returns (it is the first), else None once it is warm. A lane
        whose worker's last call was under the same schema holds the prefix
        already; a halt or a stop ends the wait."""
        if self.parallel <= 1 or lane.worker.cache_key == key:
            return None
        with self._lock:
            event = self._warming.get((task, key))
            if event is None:
                self._warming[(task, key)] = event = threading.Event()
                return event
        deadline = time.monotonic() + WARM_WAIT_S
        while not event.is_set() and time.monotonic() < deadline:
            self.check()
            if self._halt is not None:
                raise self._halt
            _work.wait_event(event, min(0.5, max(0.0, deadline - time.monotonic())))
        return None

    def _send(self, request, pid: str, n: int, on_retry, on_first=None):
        """`gateway.messages`, asked again when the stream breaks mid-answer
        (`INTERRUPTED_RETRIES`), each time as a new attempt of the packet."""
        for tries in range(INTERRUPTED_RETRIES + 1):
            try:
                return self.gateway.messages(request, idempotency_key=f"{self.run_id}.{pid}.{n}",
                                             on_delta=_runaway_guard(self._stop_requested, on_first),
                                             on_retry=on_retry)
            except GatewayError as exc:
                if exc.code != "interrupted" or tries >= INTERRUPTED_RETRIES:
                    raise
                wait = INTERRUPTED_WAIT_S[min(tries, len(INTERRUPTED_WAIT_S) - 1)]
                log.warning("%s run %s: the answer to %s broke off (%s); asking again in %.0f s",
                            self.wf.name, self.run_id, pid, exc, wait)
                self._emit("retry", packet_id=pid, attempt=tries + 1, code=exc.code,
                           retry_after=wait, message=str(exc)[:200])
                _work.wait(wait)
                self.check()
                with self._lock:
                    n = self.attempts[pid] = self.attempts.get(pid, 0) + 1
                request = replace(request, context={**(request.context or {}), "attempt": min(n, 99)})
        raise AssertionError("unreachable")

    def _validate(self, packet: dict, response) -> tuple[dict | None, str | None]:
        from pydantic import TypeAdapter, ValidationError

        if response.stop_reason == "runaway":
            return None, ("the reply stalled in blank space and was cut off; write the whole JSON "
                          "object without extra whitespace")
        if response.stop_reason == "runaway_long":
            return None, (f"the reply ran past {REPLY_CHAR_CAP} characters and was cut off; answer "
                          "with only the short JSON object the schema asks for")
        try:
            answer = response.json()
        except ValueError:
            if response.stop_reason == "max_tokens":
                # Why it ran out says what to do: no text at all is reasoning
                # that used the whole budget; text is an answer that ran on.
                # Both go to the trace and to the repair turn, in words the
                # model can act on.
                if not (response.text or "").strip():
                    return None, ("the reply hit the output limit before any answer was written "
                                  "(the reasoning used it all); reason briefly, then give the JSON "
                                  "object")
                return None, ("the reply hit the output limit before the JSON object was finished; "
                              "answer with only the short JSON object the schema asks for")
            return None, "the reply was not JSON"
        if not isinstance(answer, dict):
            return None, "the reply was not a JSON object"
        answer.setdefault("kind", packet.get("kind"))
        siblings = schema.task_kinds(self.task_of(packet), self.wf.name)
        if answer.get("kind") != packet.get("kind") and answer.get("kind") in siblings:
            # The task's one schema lists its kinds as an enum; a provider that
            # treats a schema as advice (strict: false: every non-Anthropic
            # wire) may name a sibling. The packet says which it is.
            answer["kind"] = packet.get("kind")
        if answer.get("kind") != packet.get("kind"):
            return answer, f"kind must be {packet.get('kind')!r}"
        source = self.wf.model_schema(answer["kind"])
        if source is not None:
            answer = schema.decode(answer, source)
            # The task's one schema offers its other kinds' fields too: none of
            # them is an answer to this kind, filled or not, so they are dropped
            # (a field of no kind is still refused below).
            own = set(source.get("properties") or ())
            others = schema.task_fields(self.task_of(packet), self.wf.name) - own
            answer = {k: v for k, v in answer.items() if k in own or (k not in others and v not in (None, "", [], {}))}
        try:
            TypeAdapter(self.wf.answer_models()).validate_python(answer)
        except ValidationError as exc:
            return answer, "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:6])
        return answer, None

    def _decide(self, result: dict, lane: _Lane) -> dict:
        packet = result["packet"]
        images = result.get("_images") or []
        self._rotate_if_due(packet, lane)
        w = lane.worker
        w.task = self.task_of(packet)
        # The engine's word that this look is its units' last (their budget is
        # spent and only the user could grant more): with a worker per unit,
        # nothing reads this turn again, so it is not written to the cache.
        w.last_hint = bool(packet.pop("last_for_units", False))
        content = self._content(packet, images)
        w.messages.append({"role": "user", "content": content})
        w.chars += sum(len(b.get("text", "")) for b in content if b["type"] == "text")
        w.images += sum(1 for b in content if b["type"] == "image")

        # At most two model calls a packet. A reply is refused either here
        # (not the schema) or by the engine (well-formed, but naming a label,
        # option or square the packet does not hold); either way the second
        # call is a repair turn that says why. A second unusable reply is
        # handed to the engine until it releases the packet to manual review:
        # no more calls are spent on it, and it is never served again.
        answer, problem, response, submitted = None, None, None, None
        for attempt in range(2):
            try:
                response, verdict, seq = self._call(packet, w.messages, lane)
            except _Cut:
                # The user stopped the session while this reply streamed: the
                # stream is closed, nothing is applied, and the session says
                # it stopped.
                self._emit("cut", packet_id=packet.get("packet_id"), kind=packet.get("kind"))
                return self._next(lane, wait_s=0)
            answer, problem = self._validate(packet, response)
            self.trace.call(self.run_id, worker=w.index, seq=seq, packet_id=packet.get("packet_id"),
                            kind=packet.get("kind"), capability=self.o.capability, prefix_fp=self.prefix_fp,
                            task=self.task_of(packet), model=response.model, provider=response.provider,
                            verdict=verdict, input_uncached=response.usage.input_uncached,
                            cache_read=response.usage.cache_read, cache_write=response.usage.cache_write,
                            output_tokens=response.usage.output_tokens, price_micro=response.price_micro,
                            charged_micro=response.charged_micro, cost_micro=response.cost_micro,
                            gateway_request_id=response.gateway_request_id, latency_ms=response.latency_ms,
                            valid=problem is None, attempts=response.attempts,
                            problem=problem[:300] if problem else None)
            if problem is not None:
                # The trace keeps only valid=0; this says why, and how the reply began.
                log.warning("%s run %s: %s answer to %s rejected (%s; stop %s, %s output tokens); "
                            "the reply began %r and ended %r",
                            self.wf.name, self.run_id, packet.get("kind"), packet.get("packet_id"),
                            problem, response.stop_reason, response.usage.output_tokens,
                            (response.text or "")[:300], (response.text or "")[-300:])
            else:
                submitted = self._submit(packet, answer, lane)
                problem = _refusal(submitted)
            if problem is None or attempt == 1:
                break
            with self._lock:
                self.invalid += 1
            w.messages.append({"role": "assistant", "content": [text_block(response.text or "{}")]})
            w.messages.append({"role": "user", "content": [text_block(
                f"That answer is not valid: {problem}. Reply again with only the corrected JSON object.")]})
        reply = canonical(answer) if isinstance(answer, dict) else (response.text or "{}")
        w.messages.append({"role": "assistant", "content": [text_block(reply)]})
        w.chars += len(reply)
        w.packets += 1
        w.units |= self.wf.units_of(packet)
        with self._lock:
            if problem is not None:
                self.invalid += 1
            self.packets += 1
        self._emit("answered", packet_id=packet.get("packet_id"), kind=packet.get("kind"),
                   markers=sorted(self.wf.units_of(packet)), valid=problem is None, worker=w.index,
                   charged_micro=response.charged_micro if response else 0, usage=self.usage())
        if problem is not None:
            # Spent: strike the engine until the packet is released (each
            # strike is a refusal, never a model call).
            for _ in range(STRIKES_TO_RELEASE):
                submitted = self._submit(packet, answer if isinstance(answer, dict) else {}, lane)
                if _refusal(submitted) is None or ((submitted.get("error") or {}).get("detail") or {}).get("released"):
                    break
        if submitted is not None and submitted.get("ok") and submitted["result"].get("state") == "stopped":
            return submitted["result"]
        if submitted is not None and submitted.get("ok"):
            body = submitted["result"]
            if body.get("state") == "stopped":
                return body
            if (body.get("outcome") or {}).get("state") == "reissue":
                # A partner gate changed while this packet was out: nothing was
                # applied, and `next` is the same decision on the current gates.
                with self._lock:
                    self.reissued += 1
                self._emit("reissued", packet_id=packet.get("packet_id"),
                           markers=sorted(self.wf.units_of(packet)))
            following = body.get("next")
            if isinstance(following, dict) and following.get("state"):
                if "_images" in body and "_images" not in following:
                    following = {**following, "_images": body["_images"]}
                return following
        # An invalid answer (an engine strike), a conflict or an already-applied
        # packet: ask the engine what is next rather than guessing.
        return self._next(lane)

    def _submit(self, packet: dict, answer: dict, lane: _Lane) -> dict:
        """Hand one answer to the engine. Paused while the model call was out:
        nothing was applied, and the answer in hand goes in once the pause
        lifts (no second call). Returns the tool's envelope."""
        arguments = {"session_id": self.session_id, "packet_id": packet["packet_id"],
                     "answer": answer, "include_next": True}
        if self.parallel > 1:
            arguments["parallel"] = self.parallel
            if lane.reader:
                arguments["reader"] = lane.reader
        submitted = self._invoke(self.wf.ANSWER, arguments)
        while submitted.get("ok") and submitted["result"].get("state") == "paused" \
                and submitted["result"].get("by") != "agent":
            lifted = self._park(lane, submitted["result"])
            if lifted.get("state") == "stopped":
                return {"ok": True, "result": lifted}
            submitted = self._invoke(self.wf.ANSWER, arguments)
        return submitted

    # -- ending --------------------------------------------------------------------

    def _pause(self, reason: str | None, error: GatewayError | None = None) -> None:
        if not self.session_id:
            return
        try:
            self._invoke(self.wf.STATUS, {"session_id": self.session_id, "pause": True})
        except Exception:                 # noqa: BLE001 -- pausing is best effort
            log.warning("could not pause session %s", self.session_id)
        detail = error.detail if error is not None and isinstance(error.detail, dict) else {}
        self._emit("paused", reason=reason, message=str(error) if error is not None else None,
                   credit=reason in CREDIT_CODES,
                   top_up_url=detail.get("action_url") or detail.get("top_up_url"), usage=self.usage())

    def _finish(self, status: str, reason: str | None) -> dict:
        finished = None
        if self.session_id and self.parallel > 1:
            try:
                state = _ok(self._invoke(self.wf.STATUS, {"session_id": self.session_id,
                                                          "detail": "full"}))
                self.peak_outstanding = int(state.get("outstanding_peak") or 0)
            except Exception:             # noqa: BLE001 -- a count for the summary only
                pass
        if self.session_id and status == "done":
            try:
                finished = _ok(self._invoke(self.wf.FINISH, {"session_id": self.session_id, "action": "close"}))
            except Exception as exc:      # noqa: BLE001
                reason = f"finish failed: {exc}"
        run = None
        if self.gateway_run and status not in KEPT_OPEN:
            try:
                run = self.gateway.finish_run(self.gateway_run["run_id"])
            except GatewayError as exc:
                log.warning("could not close gateway run %s: %s", self.gateway_run.get("run_id"), exc)
        summary = {
            "run_id": self.run_id, "workflow": self.wf.name, "status": status, "reason": reason,
            "project": self.o.project, "session_id": self.session_id, "packets": self.packets,
            "model_calls": self.seq, "workers": self.workers, "invalid_answers": self.invalid,
            **({"parallel_markers": self.parallel, "peak_outstanding": self.peak_outstanding,
                "reissued": self.reissued,
                "throttled_to": self._throttle.lowest if self._throttle else self.parallel}
               if self.parallel > 1 else {}),
            "charged_micro": (run or {}).get("charged_micro", self.charged),
            "charged_credits": round(((run or {}).get("charged_micro", self.charged)) / 10_000, 2),
            "gateway_run": (run or self.gateway_run or {}).get("run_id"),
            "cache": {"verdicts": dict(self.monitor.counts), "read_share": round(self.monitor.read_share(), 4),
                      "prefix": self.prefix_fp, "bte": round(self.monitor.usage.bte())},
            "tokens": {"input": self.monitor.usage.input_total, "cache_read": self.monitor.usage.cache_read,
                       "cache_write": self.monitor.usage.cache_write,
                       "output": self.monitor.usage.output_tokens},
            "finish": {k: (finished or {}).get(k) for k in ("state", "progress") if (finished or {}).get(k)},
            "seconds": None,
        }
        if (finished or {}).get("result") is not None:
            summary["result"] = finished["result"]
        row = self.trace.run(self.run_id) or {}
        if row.get("started_at"):
            summary["seconds"] = round(time.time() - row["started_at"], 1)
        self.trace.finish_run(self.run_id, status, summary)
        self._emit("finished", status=status, reason=reason, usage=self.usage())
        return summary


class GatingRun(DecisionRun):
    WORKFLOW = GATING


class QCRun(DecisionRun):
    WORKFLOW = QC


class ContrastRun(DecisionRun):
    WORKFLOW = CONTRAST


RUNS = {"gating": GatingRun, "contrast": ContrastRun, "qc": QCRun}


def run_many(projects: list, options: DecisionOptions, *, gateway: GatewayClient, parallel: int = 4,
             trace: TraceStore | None = None, on_event=None, workflow: str | None = None) -> dict:
    """Run one workflow on several projects at once, one session (and one
    rolling-worker loop) each, `parallel` at a time. The first session's first
    answer warms the shared prefix in the provider cache before the others
    start, so N sessions write the prefix once, not N times."""
    from dataclasses import replace

    from spatialagents.orchestrator import Scheduler, TaskGraph

    name = workflow or ("qc" if isinstance(options, QCOptions) else "gating")
    runner = RUNS[name]
    trace = trace or TraceStore()
    graph = TaskGraph()
    parent = f"air_{uuid.uuid4().hex[:12]}"
    trace.start_run(parent, f"{name}_many", capability=options.capability,
                    billing="dev" if gateway.dev else "credits")
    emit = on_event or (lambda event: None)

    def body(project):
        def task(ctx):
            def relay(event):
                if event.get("event") == "answered":
                    ctx.warm()
                emit({**event, "task": ctx.task.id})
            trace.task(parent, ctx.task.id, "running", label=project)
            summary = runner(replace(options, project=project), gateway=gateway, trace=trace,
                             on_event=relay).run()
            trace.task(parent, ctx.task.id, "done" if summary["status"] == "done" else "failed",
                       detail=summary)
            if summary["status"] not in ("done", "waiting_for_user", "paused"):
                raise RuntimeError(summary.get("reason") or summary["status"])
            return summary
        return task

    for project in projects:
        graph.add(f"{name}:{project}", body(project), label=project)
    result = Scheduler(graph, max_parallel=parallel, stagger_first=True, on_event=emit).run()
    summaries = {tid: graph.tasks[tid].result for tid in graph.tasks}
    report = {"run_id": parent, **{k: result[k] for k in ("done", "failed", "cancelled", "peak_parallel")},
              "tasks": result["tasks"], "sessions": summaries,
              "charged_micro": sum((s or {}).get("charged_micro", 0) for s in summaries.values())}
    trace.finish_run(parent, "done" if not result["failed"] else "failed", report)
    return report
