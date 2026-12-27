/**
 * agentPanel.js -- what an agent is doing in this viewer, and the way to stop it.
 *
 * A small NON-modal card docked in the sidebar's footer (#plexora_ai_dock,
 * index.html: under the layers and the tool cards, above the Cells control,
 * never over the viewer's channel legend), raised by an agent session's
 * events (`plexora:agent-state-changed` whose `kind` ends in `.session`, with
 * `session_id` and `event` in the payload -- gating's automatic-gating
 * session is the one that sends them today; core names no plugin). It shows:
 *
 *   - an orb and the PHASE the server says the session is in, with the marker
 *     it is on ("Inspecting · CD45"). The server owns the phase vocabulary
 *     (autogate schemas.PHASES); `PHASES` below is the one place it is
 *     spelled in JS, and a Python test pins the two together;
 *   - the latest evidence the agent showed (the bridge's `show_evidence`
 *     lands here while the panel is up), enlarged on click;
 *   - a progress line ("4 of 9 markers · CD45 accepted, moderate"), or --
 *     while QC's own deterministic pass runs, well before the first packet --
 *     that pass's own stage ("Scanning channels · scanned CD3 (120/482)"),
 *     read from `progress.bulk` (`session.bulk`: kept beside `progress` the
 *     way `phase` and `subject` already are);
 *   - Continue in background / Watch in viewer, Pause agent / Resume
 *     agent and Stop agent on one row, and a chevron that minimizes the card to a
 *     one-line bar (orb, phase, Watch in viewer while detached, the chevron
 *     back). With the whole sidebar collapsed, a chip under its expand
 *     button says an agent is still at work.
 *
 * Three things are kept apart, each its own state (`session` below):
 *
 *   - the agent running, paused or done (`paused`, `done`; the server's
 *     control.json `paused` / `stopped`);
 *   - the viewer attached or not (`attached`; control.json
 *     `viewer_detached`): attached, the session mirrors what it looks at
 *     into this tab. "Continue in background" detaches -- the run goes on,
 *     this tab gets its own view back (PlexoraAgentBridge.restore) and the
 *     card minimizes; "Watch in viewer" attaches again, and the server
 *     replays the packet the agent is on, so the viewer catches up at once.
 *     A script already under way stops at its next command, so after a
 *     detach at most one command already fetched by the bridge can still
 *     land -- the restore follows the server's answer for that reason;
 *   - the card expanded or minimized (`collapsed`). Expanding never attaches.
 *
 * Take over is the workflow's own (gating's pill, gatingAgentBridge.js): a
 * pause plus a detach on the server, which this card follows from the
 * `control` event. Resume never re-attaches: a run taken over carries on in
 * the background until Watch in viewer. A `control` event carries `paused`,
 * `viewer_attached` and the mirrored tab's `view_id`; it reaches every tab
 * on the project, and only the tab it names counts itself attached.
 *
 * On `finished` it becomes a Done card: one summary line and a Close. It
 * also gives the viewer back (PlexoraAgentBridge.restore) -- the server's own
 * teardown sends `restore_viewer` too, and whichever comes second finds no
 * lease and does nothing.
 *
 * The controls POST `{action}` to the `control.url` every event carries, so
 * core never names a plugin route, and a reloaded tab (which missed
 * `started`) attaches on the first event it does see and can still act.
 *
 * A run of Plexora's own harness (`ai.run_session`, started from the
 * launcher below or over MCP) rides the same channel with its own events
 * (plexora/ai/harness/capabilities.py AI_EVENTS): `ai_run` (the quote),
 * `ai_usage` (a usage line: packets, credits charged, cache-read share),
 * `ai_paused` and a failed `ai_finished` -- a card saying credit ran out or
 * the gateway failed, with Resume (POST /ai/v1/runs {resume_session}) beside
 * Add credits / Not now, the limit card's two-button pattern.
 *
 * The launcher: "Gate with Plexora AI" and "QC with Plexora AI" for the open
 * project, each with the estimate the gateway's price list gives ("~125
 * credits · 5 markers", GET /ai/v1/balance) before anything starts, asked
 * again when the window comes back (credits bought meanwhile). The
 * sparkle in the sidebar header (#plexora_ai_button, index.html) opens and
 * closes it when the page's licence hint carries `ai` and a project is open
 * -- hidden on Free (no nags); `openLauncher()` still opens it, and then
 * every button is disabled with the reason.
 *
 * A setup question (`needs_setup`: which values to gate on) opens the
 * existing requirements modal for this tab -- not for another tab's mirror.
 *
 * A dataset-scope gating run gates several images at once and says how each
 * stands (`progress.dataset_progress`, and its own `dataset_progress` event,
 * which reaches a tab on any of its images). The progress line becomes the
 * whole run's ("Gating 3 of 8 images in parallel · 41 of 128 markers · this
 * image: gating (4 of 16)"), and the same object is passed on as the window
 * event `plexora:agent-dataset-progress` -- `{session_id, dataset_progress,
 * done}` -- which the dataset chip and its grid (datasetNav.js,
 * datasetStrip.js) and gating's pill read; this file is their one source. In
 * that scope the mirror follows the TAB (`mirror.follow: "tab"`): the user
 * walking to another image of the run takes the mirror along (the page there
 * re-attaches it, naming its image), and the agent never moves the tab.
 *
 * What the agent says (the phase, its subject, the caption, the progress
 * and summary lines) is TYPED in, a few characters at a time, the way a
 * model's tokens arrive -- `type()` below; instant under reduced motion. The
 * typed nodes are hidden from assistive technology, and one visually hidden
 * live region carries each line whole, so a screen reader hears a sentence,
 * not a stream of letters.
 *
 * `?watch=1` in a frame is a page showing a run inside itself (a notebook
 * step): the tissue and this card only (agentPanel.css `.plx-watch`). It
 * mirrors into itself as soon as a run is up, once -- a tab that takes the
 * mirror later keeps it -- and tells the page around it how each image
 * stands (`plexora:watch`). `watch()` asks the same of an ordinary tab the
 * user was sent to.
 *
 * DOM built with createElement/textContent only: nothing an agent sends is
 * ever parsed as markup. Classic script, `window.PlexoraAgentPanel`.
 */
window.PlexoraAgentPanel = (function () {
    "use strict";

    //: The server's phases (autogate schemas.PHASES), each with the words the
    //: panel says and the orb state it draws (thinking-orbs STATE_TO_MODE keys).
    const PHASES = {
        planning: { label: "Planning", orb: "weaving" },
        analyzing: { label: "Analyzing", orb: "solving" },
        inspecting: { label: "Inspecting", orb: "searching" },
        thinking: { label: "Thinking", orb: "breathing" },
        validating: { label: "Validating", orb: "connecting" },
        waiting: { label: "Waiting for you", orb: "breathing" },
        summarizing: { label: "Summarizing", orb: "composing" },
    };

    //: How a marker's outcome reads in the progress line (autogate
    //: schemas.TERMINAL_STATES).
    const OUTCOMES = {
        accepted: "accepted",
        accepted_low_confidence: "accepted, low confidence",
        manual_review_recommended: "needs review",
        technically_failed: "failed stain, gate at the maximum",
        no_positive_population: "no positive cells, gate at the maximum",
        not_binary: "not two populations, needs review",
        insufficient_information: "not enough to decide, needs review",
        skipped_locked: "skipped, gate locked",
        skipped_excluded: "skipped, excluded",
        skipped_manual: "skipped, gated by hand",
        skipped_no_marker: "skipped, no such marker",
        skipped_no_channel: "skipped, no image channel",
        display_set: "brightness set, no gate",
    };

    //: How the bulk pass's own stage reads while it runs (QC bulk.py's stage
    //: names, and gating's one: `profiling`, each marker as it is decided).
    const BULK_STAGES = {
        profiling: "Profiling markers",
        calibrating: "Calibrating",
        scanning: "Scanning channels",
        detectors: "Looking for artifacts",
        candidates: "Ranking candidates",
        checks: "Running checks",
    };

    //: How the Done card names the way a session ended (`finished.reason`).
    const ENDINGS = {
        closed: { label: "Done", note: "" },
        committed: { label: "Done", note: "" },
        cancelled: { label: "Cancelled", note: "Cancelled" },
        rolled_back: { label: "Rolled back", note: "Gates rolled back" },
        stopped: { label: "Stopped", note: "Stopped by you" },
        // The session's own stops (capabilities_session._stop): the event's
        // `message` says why and what to do, under the summary.
        matrix_changed: { label: "Stopped", note: "Stopped: the expression values changed" },
        cells_moved: { label: "Stopped", note: "Stopped: the cells' positions changed" },
        setup_failed: { label: "Stopped", note: "Stopped: the set-up cannot carry the run" },
    };

    //: Why a Plexora AI run stopped (`ai_paused.reason`), in the user's words.
    //: Which pauses money or a raised cap answers comes with the event
    //: (`ai_paused.credit`, from biocognia.codes.CREDIT_CODES on the server);
    //: this list only covers an event from an older server.
    const CREDIT_CODES = ["insufficient_credits", "usage_limit_reached", "member_limit_reached",
                          "product_limit_reached"];
    const AI_REASONS = {
        insufficient_credits: "Your organisation's AI credits ran out",
        usage_limit_reached: "Your organisation's monthly AI limit was reached",
        member_limit_reached: "Your monthly AI limit was reached; an admin of your organisation can raise it",
        product_limit_reached: "Plexora's monthly AI limit for your organisation was reached; an admin can raise it",
        run_envelope_exceeded: "This run used everything it was quoted for",
        payment_required: "This needs a purchase; an owner can buy it at account.biocognia.com",
        run_closed: "The gateway closed this run",
        interrupted: "The connection to the AI gateway dropped mid-answer",
        ai_disabled: "AI is switched off for your organisation",
        ai_not_entitled: "This licence does not include Plexora AI",
        no_license: "Plexora AI needs this device connected to a Pro licence",
        offline_refused: "BIOCOGNIA_OFFLINE is set, so Plexora AI cannot reach the gateway",
        cancelled: "The run was cancelled",
    };
    const NO_AI = "Plexora AI is part of a Pro licence that includes AI.";

    const MINIMIZE_TITLE = "Minimize. The agent keeps working; its status stays here.";
    const EXPAND_TITLE = "Show the agent's controls";
    const STOP_TITLE = "Stop the agent. Gates it has written so far stay until you or the agent undo them.";
    const CHIP_TITLE = "An agent is working here. Click to show its controls.";
    const FLIGHT_TITLE = "The looks the agent has out at once. Click to list them.";
    //: What a look in flight is, in the user's words (the packet's kind).
    const FLIGHT_KINDS = {
        channel_audit: "Channel audit", score_review: "Score review", stain_check: "Stain check",
        visual_scan: "Overview", artifact_confirm: "Region", artifact_scope: "Region's channels",
        artifact_localize: "Region's outline", artifact_grid: "Region's outline",
        final_qc_review: "Final review", t1_strip: "Marker strip",
    };
    const DETACH_TITLE = "Give the viewer back to you. The agent keeps working in the background.";
    const ATTACH_TITLE = "Show what the agent is doing in this viewer again, from where it is now.";
    const ROLLBACK_HINT = "The agent can undo them: gating_session_finish(action=\"rollback\")";
    //: The orb is drawn from the engine's 32 px preset and shown at
    //: ORB_DISPLAY -- the phase line's height (agentPanel.css), so the orb
    //: and its words read as one thing; the bar's and the chip's are the
    //: 20 px preset.
    const ORB_SIZE = 32;
    const ORB_DISPLAY = 28;
    const CHIP_ORB_SIZE = 20;
    //: The typing effect: one "token" every TYPE_STEP_MS, and a line of any
    //: length done within TYPE_MAX_MS (a long caption types faster).
    const TYPE_STEP_MS = 26;
    const TYPE_MAX_MS = 1400;

    //: Shown inside another page of ours, to watch a run.
    const WATCH = (() => {
        try {
            return window.parent !== window && new URLSearchParams(window.location.search).has("watch");
        } catch (error) {
            return false;
        }
    })();
    if (WATCH) document.documentElement.classList.add("plx-watch");
    //: Mirror the run into this tab once its card is up; the session it was done for.
    let wanting = WATCH;
    let watchedFor = null;

    //: Whether text is typed (a probe turns it off to read lines at once).
    let typing = true;

    //: The one session this tab is showing, or null.
    let current = null;

    // -- small things -----------------------------------------------------------

    function url(path) {
        const clean = String(path || "").replace(/^\/+/, "");
        return (typeof plexoraUrl === "function") ? plexoraUrl(clean) : "/" + clean;
    }

    function datasource() {
        return (window.flaskVariables && window.flaskVariables.datasource) || "";
    }

    function bridge() {
        return window.PlexoraAgentBridge || null;
    }

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text) node.textContent = text;
        return node;
    }

    function button(className, text, title) {
        const node = el("button", className, text);
        node.type = "button";
        if (title) {
            node.title = title;
            node.setAttribute("aria-label", title);
        }
        return node;
    }

    function plural(count, one, many) {
        return `${count} ${count === 1 ? one : (many || one + "s")}`;
    }

    function toast(title, error) {
        window.PlexoraToast?.show?.({
            title, note: error ? String((error && error.message) || error) : "", lines: [], tone: "warning",
        });
    }

    //: The orb's tint when the stylesheet's is unreadable: agentPanel.css
    //: --plx-agent-ink, the silver the panel's words are set in.
    const INK = "#b8c0cc";

    /** The panel's ink (--plx-agent-ink on the card), so the orb and the
     *  words beside it are one colour. */
    function ink(node) {
        try {
            return window.getComputedStyle(node || document.documentElement)
                .getPropertyValue("--plx-agent-ink").trim() || INK;
        } catch (error) {
            return INK;
        }
    }

    function reducedMotion() {
        try {
            return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
        } catch (error) {
            return false;
        }
    }

    /**
     * Put `text` into `node` progressively. What is already on screen and
     * matches the start of the new text stays (so "3 of 9 markers" growing a
     * clause only types the clause); the rest arrives a token at a time.
     * Asking for the text a node already shows, or is already typing, is a
     * no-op, so render() may call this on every event.
     */
    function type(node, text) {
        const full = String(text || "");
        const running = node._plxTyper;
        if (running && running.full === full) return;
        if (!running && node.textContent === full) return;
        if (running) clearTimeout(running.timer);
        node._plxTyper = null;
        if (!typing || !full || reducedMotion() || typeof setTimeout !== "function") {
            node.classList.remove("is-typing");
            node.textContent = full;
            return;
        }
        const shown = node.textContent;
        let at = 0;
        while (at < shown.length && at < full.length && shown[at] === full[at]) at += 1;
        const step = Math.max(1, Math.ceil((full.length - at) * TYPE_STEP_MS / TYPE_MAX_MS));
        const typer = { full, timer: null };
        node._plxTyper = typer;
        node.classList.add("is-typing");
        node.textContent = full.slice(0, at);
        const tick = () => {
            if (node._plxTyper !== typer) return;
            // Tokens are uneven: now and then one runs a character longer, and
            // one never stops just short of a space.
            let next = Math.min(full.length, at + step + (at % 5 === 3 ? 1 : 0));
            if (full[next] === " ") next += 1;
            at = Math.min(full.length, next);
            node.textContent = full.slice(0, at);
            if (at >= full.length) {
                node._plxTyper = null;
                node.classList.remove("is-typing");
                return;
            }
            typer.timer = setTimeout(tick, TYPE_STEP_MS);
        };
        typer.timer = setTimeout(tick, TYPE_STEP_MS);
    }

    function stopTyping(node) {
        const running = node && node._plxTyper;
        if (!running) return;
        clearTimeout(running.timer);
        node._plxTyper = null;
        node.classList.remove("is-typing");
    }

    function mountOrb(canvas, state, size, display) {
        const orb = window.PlexoraOrb;
        if (!orb || typeof orb.mount !== "function") {
            canvas.setAttribute("data-orb", "static");
            return null;
        }
        try {
            return orb.mount(canvas, { state, size, display, tint: ink(canvas.parentNode), dark: true });
        } catch (error) {
            canvas.setAttribute("data-orb", "static");
            return null;
        }
    }

    function orbState(phase) {
        return (PHASES[phase] || PHASES.thinking).orb;
    }

    function phaseLabel(phase) {
        return (PHASES[phase] || { label: "Working" }).label;
    }

    // -- the card -------------------------------------------------------------------

    function build(id) {
        const root = el("section", "plx-agent-panel is-active");
        root.setAttribute("role", "region");
        root.setAttribute("aria-label", "Agent");
        // Whole lines for a screen reader; the typed ones are aria-hidden.
        const live = el("p", "plx-agent-live");
        live.setAttribute("role", "status");
        live.setAttribute("aria-live", "polite");
        root.dataset.phase = "planning";

        const head = el("header", "plx-agent-head");
        const orbCanvas = el("canvas", "plx-agent-orb");
        const phase = el("div", "plx-agent-phase");
        const phaseName = el("span", "plx-agent-phase-name", "Starting");
        const subject = el("span", "plx-agent-subject");
        subject.hidden = true;
        phase.setAttribute("aria-hidden", "true");
        phase.append(phaseName, subject);
        const toggle = button("plx-agent-toggle", "", MINIMIZE_TITLE);
        toggle.setAttribute("aria-expanded", "true");
        head.append(orbCanvas, phase, toggle);

        const evidence = el("figure", "plx-agent-evidence");
        evidence.hidden = true;
        const thumbButton = button("plx-agent-thumb-button", "", "Enlarge");
        const thumb = el("img", "plx-agent-thumb");
        thumb.alt = "";
        thumbButton.appendChild(thumb);
        const caption = el("figcaption", "plx-agent-caption");
        caption.setAttribute("aria-hidden", "true");
        evidence.append(thumbButton, caption);

        // What the agent is doing, in words for the user (the server's
        // `narration`) -- never the question put to the agent.
        const narration = el("p", "plx-agent-narration");
        narration.setAttribute("aria-hidden", "true");
        narration.hidden = true;
        // Several looks out at once (a run's lanes): a chip saying how many,
        // opening the list of them -- each with how long it has been out.
        const flight = el("div", "plx-agent-flight");
        flight.hidden = true;
        const flightChip = button("plx-agent-flight-chip", "", FLIGHT_TITLE);
        flightChip.setAttribute("aria-expanded", "false");
        const flightList = el("ul", "plx-agent-flight-list");
        flightList.hidden = true;
        flight.append(flightChip, flightList);
        const limit = el("div", "plx-agent-limit");
        limit.setAttribute("role", "alertdialog");
        limit.hidden = true;
        const limitText = el("p", "plx-agent-limit-text");
        const limitActions = el("div", "plx-agent-limit-actions");
        const limitGo = button("plx-button plx-button-primary plx-agent-button", "Keep going");
        const limitStop = button("plx-button plx-agent-button", "Stop, flag for review");
        limitActions.append(limitGo, limitStop);
        limit.append(limitText, limitActions);
        // A Plexora AI run paused (credit, the gateway): Resume, and a way to
        // top up or put it off -- the limit card's two buttons.
        const credit = el("div", "plx-agent-limit plx-agent-credit");
        credit.setAttribute("role", "alertdialog");
        credit.hidden = true;
        const creditText = el("p", "plx-agent-limit-text");
        const creditActions = el("div", "plx-agent-limit-actions");
        const creditResume = button("plx-button plx-button-primary plx-agent-button", "Resume");
        creditResume.dataset.action = "ai-resume";
        const creditOther = button("plx-button plx-agent-button", "Not now");
        creditOther.dataset.action = "ai-later";
        creditActions.append(creditResume, creditOther);
        credit.append(creditText, creditActions);
        const progress = el("p", "plx-agent-progress", "Getting ready");
        progress.setAttribute("aria-hidden", "true");
        // What a Plexora AI run has spent: packets, credits, cache share.
        const usage = el("p", "plx-agent-usage");
        usage.hidden = true;
        // How the user's note was read (`ai_context`): what the run stands on.
        const context = el("p", "plx-agent-context");
        context.hidden = true;
        const summary = el("p", "plx-agent-summary");
        summary.hidden = true;
        const report = el("p", "plx-agent-report");
        report.hidden = true;
        const hint = el("p", "plx-agent-hint");
        hint.hidden = true;

        const actions = el("div", "plx-agent-actions");
        // The viewer's own: quiet, so Pause and Stop keep their weight.
        const viewer = button("plx-button plx-agent-button plx-agent-button-quiet", "Continue in background");
        viewer.dataset.action = "detach";
        viewer.title = DETACH_TITLE;
        const pause = button("plx-button plx-agent-button", "Pause agent");
        pause.dataset.action = "pause";
        const stop = button("plx-button plx-button-danger plx-agent-button", "Stop agent");
        stop.dataset.action = "stop";
        stop.title = STOP_TITLE;
        const close = button("plx-button plx-button-primary plx-agent-button", "Close");
        close.dataset.action = "close";
        close.hidden = true;
        actions.append(viewer, pause, stop, close);

        // The status lines (progress, spend, how the note was read) sit
        // together, tighter than the panel's own gap.
        const meta = el("div", "plx-agent-meta");
        meta.append(progress, usage, context);
        root.append(live, head, narration, flight, limit, credit, evidence, meta, summary, report, hint, actions);

        // Minimized: one line that still says what the agent is doing.
        const bar = el("div", "plx-agent-bar");
        bar.setAttribute("role", "region");
        bar.setAttribute("aria-label", "Agent");
        bar.hidden = true;
        const barCanvas = el("canvas", "plx-agent-orb plx-agent-orb-chip");
        const barText = el("span", "plx-agent-bar-text");
        const barWatch = button("plx-button plx-agent-button plx-agent-button-quiet plx-agent-bar-watch",
                                "Watch in viewer");
        barWatch.title = ATTACH_TITLE;
        barWatch.hidden = true;
        const barToggle = button("plx-agent-toggle", "", EXPAND_TITLE);
        barToggle.setAttribute("aria-expanded", "false");
        bar.append(barCanvas, barText, barWatch, barToggle);

        // With the whole sidebar collapsed (and the dock with it), a chip
        // under the sidebar's expand button.
        const chip = button("plx-agent-chip", "", CHIP_TITLE);
        chip.hidden = true;
        const chipCanvas = el("canvas", "plx-agent-orb plx-agent-orb-chip");
        const chipText = el("span", "plx-agent-chip-text", "Agent");
        chip.append(chipCanvas, chipText);

        const dock = document.getElementById("plexora_ai_dock");
        const wrapper = document.getElementById("openseadragon_wrapper");
        const host = dock || wrapper || document.body;
        if (dock) {
            root.classList.add("is-docked");
            bar.classList.add("is-docked");
            dock.hidden = false;
        }
        // In the sidebar's dock where the page has one; over the image (a
        // page without it), in the canvas layout's bottom-right corner above
        // the legend rather than over it.
        const layout = !dock && wrapper ? window.PlexoraCanvasLayout : null;
        if (!layout?.place?.(root, { corner: "bottom-right", order: 20, id: "agent" })) host.appendChild(root);
        if (!layout?.place?.(bar, { corner: "bottom-right", order: 21, id: "agent-bar" })) host.appendChild(bar);
        // The chip (sidebar collapsed) goes under the caption, not on it.
        if (!(wrapper && window.PlexoraCanvasLayout?.place?.(chip, { corner: "top-left", order: 20, id: "agent-chip" }))) {
            (wrapper || document.body).appendChild(chip);
        }

        const session = {
            id, root, bar, chip, host, dock,
            els: { live, orbCanvas, phaseName, subject, toggle, evidence, thumb, thumbButton, caption,
                   narration, flight, flightChip, flightList, limit, limitText, limitGo, limitStop,
                   credit, creditText, creditResume, creditOther, usage, context,
                   progress, summary, report, hint, viewer, pause, stop, close,
                   barCanvas, barText, barWatch, barToggle, chipCanvas, chipText },
            orb: null, barOrb: null, chipOrb: null, observer: null,
            control: null, phase: "planning", subject: "", progress: null, lastLine: "",
            paused: false, done: false, collapsed: false, stopping: false, switching: false,
            // Not assumed: a card adopted from a mid-run event may belong to
            // a session started with mirror=false. The launcher, `started`
            // and `control` say when this tab is being mirrored into.
            attached: false,
            evidence: null, viewId: null,
            // The looks out now, by packet id, in the order they went out:
            // an answer removes its own, whatever order they come back in.
            inFlight: new Map(), flightOpen: false, flightTimer: null,
            // The newest progress taken (`progress.at`): an older one arriving
            // late is not shown, so the counts never step back.
            progressAt: 0,
        };
        session.orb = mountOrb(orbCanvas, orbState("planning"), ORB_SIZE, ORB_DISPLAY);

        toggle.addEventListener("click", () => collapse(session));
        barToggle.addEventListener("click", () => expand(session));
        chip.addEventListener("click", () => openFromChip(session));
        viewer.addEventListener("click", () => (session.attached ? detachViewer(session) : attachViewer(session)));
        barWatch.addEventListener("click", () => attachViewer(session));
        pause.addEventListener("click", () => togglePause(session));
        stop.addEventListener("click", () => stopSession(session));
        limitGo.addEventListener("click", () => answerLimit(session, "continue"));
        limitStop.addEventListener("click", () => answerLimit(session, "stop"));
        creditResume.addEventListener("click", () => resumeRun(session));
        creditOther.addEventListener("click", () => creditLater(session));
        close.addEventListener("click", () => detach(session));
        flightChip.addEventListener("click", () => {
            session.flightOpen = !session.flightOpen;
            renderFlight(session);
        });
        thumbButton.addEventListener("click", () => enlarge(session));
        watchSidebar(session);
        return session;
    }

    function attach(id) {
        if (current) detach(current);
        current = build(id);
        closeLauncher();
        syncLaunchChip();
        return current;
    }

    function detach(session) {
        if (!session) return;
        session.orb?.destroy();
        session.barOrb?.destroy();
        session.chipOrb?.destroy();
        session.orb = null;
        session.barOrb = null;
        session.chipOrb = null;
        session.observer?.disconnect?.();
        session.observer = null;
        session.root.remove();
        session.bar.remove();
        session.chip.remove();
        if (session.dock && !session.dock.children.length) session.dock.hidden = true;
        Object.values(session.els).forEach(stopTyping);
        if (current === session) current = null;
        syncLaunchChip();
    }

    /** "Scanning channels · scanned CD3 (120/482)" -- the bulk pass's own
     *  stage, message and step, while `bulk.state` says it is still running
     *  (`progress.bulk`, QC's engine folding `bulk_progress` in). */
    function bulkStageLine(bulk) {
        const stage = BULK_STAGES[bulk.stage] || "Working";
        const message = bulk.message ? ` · ${bulk.message}` : "";
        const total = Number(bulk.total);
        const step = Number.isFinite(total) && total > 1
            ? ` (${Math.max(0, Math.min(total, Math.floor(Number(bulk.done) || 0)))}/${total})` : "";
        return `${stage}${message}${step}`;
    }

    //: How an image of a dataset run stands, as "this image: ..." says it
    //: (`dataset_progress.images[name].state`). The first three are the
    //: agent at work on it, and carry its marker count.
    const IMAGE_STATES = {
        profiling: "profiling", gating: "gating", checking: "checking",
        queued: "queued", done: "done", review: "needs review",
    };
    const IMAGE_ACTIVE = new Set(["profiling", "gating", "checking"]);

    /** "Gating 3 of 8 images in parallel · 41 of 128 markers · this image:
     *  gating (4 of 16)" -- a dataset run's whole picture, and where the
     *  image on this tab is in it; "" outside a dataset run. */
    function datasetLine(dataset) {
        const counts = dataset && dataset.counts;
        if (!counts || typeof counts !== "object") return "";
        const n = (key) => Math.max(0, Math.floor(Number(counts[key]) || 0));
        const total = n("images_total");
        if (!total) return "";
        const parts = [`Gating ${n("images_active")} of ${total} ${total === 1 ? "image" : "images"} in parallel`];
        if (n("markers_total")) parts.push(`${n("markers_done")} of ${plural(n("markers_total"), "marker")}`);
        const images = dataset.images && typeof dataset.images === "object" ? dataset.images : {};
        const here = images[datasource()];
        const word = here && IMAGE_STATES[here.state];
        if (word) {
            const done = Math.max(0, Math.floor(Number(here.markers_done) || 0));
            const of = Math.max(0, Math.floor(Number(here.markers_total) || 0));
            parts.push(IMAGE_ACTIVE.has(here.state) && of
                ? `this image: ${word} (${done} of ${of})` : `this image: ${word}`);
        }
        return parts.join(" · ");
    }

    /** The progress line's first clause, outside a bulk pass: a dataset
     *  run's own line (above) in that scope, else "N of M channels" from
     *  `by_type.channel` (QC) when it is there, else the generic units
     *  count every workflow (gating included) always sends. */
    function unitsLine(session, progress) {
        const dataset = datasetLine(session.datasetProgress);
        if (dataset) return dataset;
        const channels = progress.by_type && progress.by_type.channel;
        if (channels && Number(channels.total) > 0) {
            return `${Number(channels.done) || 0} of ${plural(Number(channels.total), "channel")}`;
        }
        if (Number.isFinite(Number(progress.units_total)) && Number(progress.units_total) > 0) {
            const noun = (session.labels && session.labels.unit_noun) || "marker";
            return `${Number(progress.units_done) || 0} of ${plural(Number(progress.units_total), noun)}`;
        }
        return "";
    }

    /** A short, secondary clause for the other unit types QC's `by_type`
     *  carries ("checks 2/6"), when there are any. */
    function otherCountsLine(progress) {
        const by = progress.by_type || {};
        const parts = [];
        if (by.check && Number(by.check.total) > 0) {
            parts.push(`checks ${Number(by.check.done) || 0}/${by.check.total}`);
        }
        if (by.candidate && Number(by.candidate.total) > 0) {
            parts.push(`regions ${Number(by.candidate.done) || 0}/${by.candidate.total}`);
        }
        return parts.join(" · ");
    }

    // -- several looks at once -------------------------------------------------------

    /** The look out longest (the Map keeps the order they went out in). */
    function oldestFlight(session) {
        for (const entry of session.inFlight.values()) return entry;
        return null;
    }

    /** The headline follows the look out longest: it stays put while newer
     *  ones come and go, rather than flicking between lanes. */
    function syncHeadline(session) {
        const first = oldestFlight(session);
        if (!first) return;
        session.subject = first.subject;
        session.narration = first.narration;
    }

    function flightAdd(session, payload) {
        if (payload.packet_id === undefined || payload.packet_id === null) return false;
        const id = String(payload.packet_id);
        const subject = payload.subject || payload.marker
            || (Array.isArray(payload.markers) ? payload.markers.join(", ") : "");
        const known = session.inFlight.get(id);
        session.inFlight.set(id, {
            id, kind: payload.kind ? String(payload.kind) : "",
            subject: subject ? String(subject) : "",
            narration: payload.narration ? String(payload.narration) : "",
            since: known ? known.since : Date.now(), status: known ? known.status : "",
        });
        return true;
    }

    /** The looks out, from a run's snapshot (`session.in_flight`: a reloaded
     *  tab lists every one, not just the next to be issued). */
    function seedFlight(session, items) {
        if (!Array.isArray(items) || !items.length) return;
        for (const item of items) {
            if (!item || typeof item !== "object") continue;
            const units = Array.isArray(item.units) ? item.units.map((u) => String(u).split("::").pop()) : [];
            flightAdd(session, { packet_id: item.packet_id, kind: item.kind, subject: units.join(", ") });
        }
        syncHeadline(session);
        if (!session.done) render(session);
    }

    /** "CD45 accepted, moderate": the progress line's last clause for a
     *  unit an answer closed. */
    function closeLine(session, payload) {
        const own = session.labels && session.labels.outcomes;
        const words = (typeof payload.outcome_text === "string" && payload.outcome_text)
            || (own && own[payload.state]) || OUTCOMES[payload.state]
            || String(payload.state || "closed").replace(/_/g, " ");
        const confidence = typeof payload.confidence === "string" && payload.confidence
            && payload.state !== "accepted_low_confidence" ? `, ${payload.confidence}` : "";
        session.lastLine = `${payload.marker || "A marker"} ${words}${confidence}`;
        session.els.progress.title = payload.reason ? String(payload.reason) : "";
    }

    function flightDrop(session, packetId) {
        if (packetId === undefined || packetId === null) return;
        session.inFlight.delete(String(packetId));
    }

    function elapsed(since) {
        const s = Math.max(0, Math.round((Date.now() - since) / 1000));
        return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
    }

    function flightText(entry) {
        const what = FLIGHT_KINDS[entry.kind] || "Look";
        return `${what}${entry.subject ? ` · ${entry.subject}` : ""} · ${elapsed(entry.since)}`
            + (entry.status ? ` · ${entry.status}` : "");
    }

    function stopFlightTimer(session) {
        if (session.flightTimer !== null && typeof clearInterval === "function") clearInterval(session.flightTimer);
        session.flightTimer = null;
    }

    /** The chip ("3 at once") and, opened, the list of looks out: rows kept
     *  by packet id, so an answer removes its own row and the rest stay put.
     *  One timer ticks the elapsed times while the list is open -- no
     *  re-render of the card for it. */
    function renderFlight(session) {
        const { els } = session;
        const n = session.inFlight.size;
        els.flight.hidden = n < 2 || session.done;
        if (els.flight.hidden) {
            els.flightList.hidden = true;
            stopFlightTimer(session);
            return;
        }
        els.flightChip.textContent = `${n} at once`;
        els.flightChip.setAttribute("aria-expanded", String(session.flightOpen));
        els.flightChip.classList.toggle("is-open", session.flightOpen);
        els.flightList.hidden = !session.flightOpen;
        if (!session.flightOpen) {
            stopFlightTimer(session);
            return;
        }
        // Rows never move: a look that went out later is added at the end,
        // and an answered one's row is taken out wherever it is.
        const rows = new Map();
        for (const row of Array.from(els.flightList.children)) {
            if (session.inFlight.has(row.dataset.packet)) rows.set(row.dataset.packet, row);
            else row.remove();
        }
        for (const entry of session.inFlight.values()) {
            let row = rows.get(entry.id);
            if (!row) {
                row = el("li", "plx-agent-flight-row");
                row.dataset.packet = entry.id;
                els.flightList.appendChild(row);
            }
            const text = flightText(entry);
            if (row.textContent !== text) row.textContent = text;
            row.classList.toggle("is-retrying", Boolean(entry.status));
        }
        if (session.flightTimer === null && typeof setInterval === "function") {
            session.flightTimer = setInterval(() => {
                if (session.done || !session.flightOpen || session.inFlight.size < 2) {
                    stopFlightTimer(session);
                    return;
                }
                for (const row of Array.from(els.flightList.children)) {
                    const entry = session.inFlight.get(row.dataset.packet);
                    if (entry) row.textContent = flightText(entry);
                }
            }, 1000);
        }
    }

    function render(session) {
        const { els } = session;
        const label = session.paused ? "Paused" : (session.pending ? "Starting" : phaseLabel(session.phase));
        const head = `AI agent ${label.toLowerCase()}`;
        type(els.phaseName, head);
        type(els.subject, session.subject ? ` · ${session.subject}` : "");
        els.subject.hidden = !session.subject;
        session.root.dataset.phase = session.phase;
        session.root.classList.toggle("is-paused", session.paused);
        els.pause.textContent = session.paused ? "Resume agent" : "Pause agent";
        els.pause.dataset.action = session.paused ? "resume" : "pause";
        // A card up before its session exists has nothing to pause or stop yet.
        els.pause.disabled = session.stopping || Boolean(session.pending);
        els.stop.disabled = session.stopping || Boolean(session.pending);
        const busy = session.stopping || Boolean(session.pending) || session.switching;
        els.viewer.textContent = session.attached ? "Continue in background" : "Watch in viewer";
        els.viewer.dataset.action = session.attached ? "detach" : "attach";
        els.viewer.title = session.attached ? DETACH_TITLE : ATTACH_TITLE;
        els.viewer.disabled = busy;
        els.barWatch.hidden = session.attached || session.done;
        els.barWatch.disabled = busy;
        session.root.classList.toggle("is-detached", !session.attached);
        type(els.barText, `${head}${session.subject ? ` · ${session.subject}` : ""}`);
        els.chipText.textContent = `Agent · ${label}`;
        const line = [];
        const progress = session.progress || {};
        const bulk = session.bulk || {};
        // A dataset run profiles some images while it gates others: its own
        // line says both, so it stands in for the bulk pass's stage.
        if (bulk.state === "bulk_running" && bulk.stage && !datasetLine(session.datasetProgress)) {
            line.push(bulkStageLine(bulk));
        } else {
            const units = unitsLine(session, progress);
            if (units) line.push(units);
            const others = otherCountsLine(progress);
            if (others) line.push(others);
        }
        if (session.lastLine) line.push(session.lastLine);
        if (session.paused && session.inFlight.size && !session.stopping) {
            // A pause stops new looks; the ones out finish, and their answers
            // are kept for the resume (never asked again, never paid twice).
            line.push(`${plural(session.inFlight.size, "look")} already out kept for when you resume`);
        }
        if (session.stopping) {
            line.push(session.inFlight.size ? `Stopping · cutting ${plural(session.inFlight.size, "look")} short`
                                            : "Stopping");
        }
        if (line.length) type(els.progress, line.join(" · "));
        renderFlight(session);
        els.narration.hidden = !session.narration;
        if (session.narration) type(els.narration, session.narration);
        const spent = usageLine(session);
        els.usage.hidden = !spent;
        if (spent && els.usage.textContent !== spent) els.usage.textContent = spent;
        const read = contextLine(session.aiContext);
        els.context.hidden = !read.text;
        if (read.text && els.context.textContent !== read.text) els.context.textContent = read.text;
        els.context.title = read.title;
        const said = session.narration ? ` ${session.narration}` : "";
        const spoken = `${head}${session.subject ? ` · ${session.subject}` : ""}.${said} ${line.join(" · ")}`;
        if (els.live.textContent !== spoken) els.live.textContent = spoken;
        const state = orbState(session.phase);
        session.orb?.setState(state);
        session.barOrb?.setState(state);
        session.chipOrb?.setState(state);
        if (session.paused) {
            session.orb?.pause();
            session.barOrb?.pause();
            session.chipOrb?.pause();
        } else if (!session.done) {
            if (!session.collapsed) session.orb?.resume();
            session.barOrb?.resume();
            session.chipOrb?.resume();
        }
        syncChip(session);
    }

    function credits(value) {
        const n = Number(value) || 0;
        return n >= 100 ? String(Math.round(n)) : String(Math.round(n * 10) / 10);
    }

    /** "Plexora AI · 12 packets · 3.4 credits · 87% from cache", or the
     *  quote before the first packet; "" when no harness run drives this.
     *  Counted over the whole session (`session_*`): a resumed run goes on
     *  from what the session had spent, not from zero. */
    function usageLine(session) {
        const used = session.aiUsage;
        const packets = Number(used && (used.session_packets ?? used.packets)) || 0;
        if (used && packets > 0) {
            const parts = ["Plexora AI", plural(packets, "packet"),
                           `${credits(used.session_charged_credits ?? used.charged_credits)} credits`];
            const share = Number(used.cache_read_share);
            if (Number.isFinite(share) && share > 0) parts.push(`${Math.round(share * 100)}% from cache`);
            return parts.join(" · ");
        }
        if (session.aiRun && session.aiRun.quote_credits !== undefined && session.aiRun.quote_credits !== null) {
            return `Plexora AI · at most ${credits(session.aiRun.quote_credits)} credits`;
        }
        return session.aiRun ? "Plexora AI" : "";
    }

    /** How the run read the user's note, from `ai_context`: one line
     *  ("Context: melanoma · skin · every marker") and, on hover, the note as
     *  typed, its normalised form and anything left unclear. A note that
     *  could not be interpreted says so in the line itself ("Your note was
     *  passed on unread"), not only on hover. Strings only. */
    function contextLine(reading) {
        if (!reading || typeof reading !== "object") return { text: "", title: "" };
        const said = reading.interpretation && typeof reading.interpretation === "object" ? reading.interpretation : {};
        const ctx = said.context && typeof said.context === "object" ? said.context : {};
        const scope = said.gating_scope && typeof said.gating_scope === "object" ? said.gating_scope : {};
        const parts = ["disease", "tissue", "species"].map((k) => ctx[k]).filter((v) => typeof v === "string" && v);
        const units = Number(reading.units) || 0;
        const requested = Array.isArray(scope.requested_markers) ? scope.requested_markers.map(String) : [];
        if (scope.mode === "selected_markers" && requested.length) {
            parts.push(requested.length <= 4 ? `only ${requested.join(", ")}` : `only ${plural(requested.length, "marker")}`);
        } else if (Array.isArray(scope.excluded_markers) && scope.excluded_markers.length) {
            parts.push(`skipping ${scope.excluded_markers.map(String).join(", ")}`);
        } else {
            parts.push(units ? `all ${plural(units, "marker")}` : "every marker");
        }
        const unclear = Array.isArray(said.ambiguities) ? said.ambiguities.map(String) : [];
        const title = [
            said.original_text ? `You wrote: ${String(said.original_text)}` : "",
            said.normalized_text ? `Read as: ${String(said.normalized_text)}` : "",
            said.source === "unprocessed" ? "Passed on as written (it could not be interpreted)." : "",
            said.problem ? `Why: ${String(said.problem)}` : "",
            ...unclear.map((a) => `Unclear: ${a}`),
        ].filter(Boolean).join("\n");
        if (said.source === "unprocessed") {
            return { text: `Your note was passed on unread · ${parts[parts.length - 1]} · see note`, title };
        }
        return { text: `Context: ${parts.join(" · ")}${unclear.length ? " · see note" : ""}`, title };
    }

    /** What the paused-run card shows, from an `ai_paused` / failed
     *  `ai_finished` event: only strings, and `resume` only as an object. */
    function pauseOf(payload, reason, message) {
        return {
            reason: reason ? String(reason) : "",
            message: message ? String(message) : "",
            top_up_url: typeof payload.top_up_url === "string" ? payload.top_up_url : "",
            resume: payload.resume && typeof payload.resume === "object" ? payload.resume : null,
        };
    }

    /** The paused-run card: why, Resume, and Add credits (when the gateway
     *  gave a top-up page) or Not now. */
    function showCredit(session) {
        const { els } = session;
        const pause = session.aiPause;
        els.credit.hidden = !pause;
        if (!pause) return;
        const reason = String(pause.reason || "");
        const said = AI_REASONS[reason]
            || (pause.message ? `Plexora AI could not continue: ${pause.message}` : "Plexora AI could not continue");
        const credit = typeof pause.credit === "boolean" ? pause.credit : CREDIT_CODES.includes(reason);
        const tail = credit
            ? ". Everything decided so far is kept; once there is credit (or the limit is raised), resume where it stopped."
            : ". Everything decided so far is kept; resume when you are ready.";
        els.creditText.textContent = said + tail;
        els.creditResume.disabled = Boolean(session.resuming) || !pause.resume;
        els.creditOther.textContent = pause.top_up_url ? "Add credits" : "Not now";
        els.creditOther.dataset.action = pause.top_up_url ? "ai-top-up" : "ai-later";
    }

    async function resumeRun(session) {
        const pause = session.aiPause;
        if (!pause || !pause.resume || session.resuming) return;
        session.resuming = true;
        showCredit(session);
        try {
            await startRun(pause.resume);
            session.aiPause = null;
            session.lastLine = "Resuming";
        } catch (error) {
            toast("Plexora AI did not resume", error);
        } finally {
            session.resuming = false;
            showCredit(session);
            if (!session.done) render(session);
        }
    }

    function creditLater(session) {
        const pause = session.aiPause;
        if (pause && pause.top_up_url) {
            openExternal(String(pause.top_up_url));
            return;
        }
        session.aiPause = null;
        showCredit(session);
    }

    function openExternal(target) {
        if (!/^https:\/\//.test(target)) return;
        if (window.PlexoraDesktop && typeof window.PlexoraDesktop.openUrl === "function") {
            Promise.resolve(window.PlexoraDesktop.openUrl(target)).catch(() => {});
            return;
        }
        if (typeof window.open === "function") window.open(target, "_blank", "noopener");
    }

    // -- Plexora AI runs ------------------------------------------------------------

    async function aiFetch(path, options = {}) {
        const response = await fetch(url(path), Object.assign({
            credentials: "same-origin", headers: { "Accept": "application/json", "Content-Type": "application/json" },
        }, options));
        const body = await response.json().catch(() => ({}));
        if (!response.ok || body.success === false) {
            const error = new Error(body.error || `HTTP ${response.status}`);
            error.status = response.status;
            error.body = body;
            throw error;
        }
        return body;
    }

    /** POST /ai/v1/runs; resolves the run (`{run_id, job_id}`). */
    function startRun(args) {
        return aiFetch("ai/v1/runs", { method: "POST", body: JSON.stringify(args) });
    }

    function aiAllowed() {
        const pro = window.PlexoraPro;
        return Boolean(pro && typeof pro.allows === "function" && pro.allows("ai"));
    }

    //: The launcher's card, or null.
    let launcher = null;

    //: Plexora AI's tools: the name and line the launcher shows, its action,
    //: and the unit its estimate counts. Which of them a project is offered
    //: is MODALITIES' call, and then the estimate's (a tool its data cannot
    //: run is left out, not shown disabled).
    const KINDS = [
        { kind: "gating", name: "AI Gating", label: "Gate with Plexora AI", noun: "marker",
          about: "Automatically phenotype cells using marker expression and image context.",
          context: { start: "Start gating",
                     help: "Every marker is gated unless you ask for fewer, e.g. \u201conly gate CD3 and CD8\u201d." } },
        { kind: "contrast", name: "AI Auto Contrast", label: "Set contrast with Plexora AI",
          noun: "contrast grid",
          about: "Set how bright each marker is drawn: a faint background floor, bright cells "
              + "with their structure, nothing clipped. Gating then skips this step." },
        { kind: "qc", name: "AI Quality Control", label: "QC with Plexora AI", noun: "channel",
          about: "Detect focus, registration, segmentation and other image-quality issues." },
        // Both in one run (ai.run_session kind qc_gating): QC first, then
        // gating, which reuses QC's stain verdicts and leaves out the cells QC
        // flagged. The note, as for gating, goes to the gating step.
        { kind: "qc_gating", name: "AI QC + Gating", label: "QC, then gate with Plexora AI",
          noun: "marker",
          about: "Check image quality first, then gate every marker using what QC found. "
              + "The estimate covers both.",
          context: { start: "Start QC and gating",
                     help: "QC checks every channel; then every marker is gated unless you ask "
                         + "for fewer, e.g. \u201conly gate CD3 and CD8\u201d." } },
    ];

    function launchHost() {
        return document.getElementById("openseadragon_wrapper") || document.body;
    }

    /** The sidebar header's AI button (#plexora_ai_button): with an `ai`
     *  licence hint it opens the launcher (or closes it when it is up).
     *  Without one it is not on the page (index.html), and hidden here too
     *  should the licence lapse while the page is open: not granted, not
     *  shown. */
    function syncLaunchChip() {
        const spark = document.getElementById("plexora_ai_button");
        if (!spark) return null;
        if (!spark.dataset.bound) {
            spark.dataset.bound = "1";
            spark.addEventListener("click", () => {
                if (launcher) closeLauncher();
                else if (aiAllowed()) openLauncher();
            });
        }
        spark.hidden = !aiAllowed();
        spark.setAttribute("aria-expanded", launcher ? "true" : "false");
        return spark;
    }

    function closeLauncher() {
        if (!launcher) return;
        launcher.root.remove();
        launcher.backdrop?.remove();
        if (typeof document.removeEventListener === "function") {
            document.removeEventListener("keydown", launcher.onKey);
            document.removeEventListener("visibilitychange", launcher.onReturn);
        }
        if (typeof window.removeEventListener === "function") window.removeEventListener("focus", launcher.onReturn);
        launcher = null;
        syncLaunchChip();
        document.getElementById("plexora_ai_button")?.focus?.();
    }

    /** "2,000": whole credits from 100 up, one decimal under it. */
    function creditCount(value) {
        const n = Number(value) || 0;
        const rounded = n >= 100 ? Math.round(n) : Math.round(n * 10) / 10;
        return rounded.toLocaleString("en-US");
    }

    /** One tool's state from the balance answer: `{disabled, credits, detail}`,
     *  or `{omit: true}` when the open project's data cannot run it. */
    function kindState(kind, answer) {
        if (!aiAllowed()) return { disabled: true, detail: NO_AI };
        if (!datasource()) return { disabled: true, detail: "Open a project first." };
        if (current && !current.done) return { disabled: true, detail: "An agent session is already running here." };
        if (!answer) return { disabled: true, detail: "Estimating" };
        if (answer.error) return { disabled: true, detail: String(answer.error) };
        const estimate = (answer.estimates || {})[kind.kind] || {};
        const units = Number(estimate.units) || 0;
        // The tool applies but cannot run on this data as it stands (gating
        // with no marker matching an image channel): said, not hidden.
        if (estimate.blocked) return { disabled: true, detail: String(estimate.blocked) };
        if (estimate.unavailable || units <= 0) return { omit: true };
        const cost = `up to ${creditCount(estimate.credits)} credits`;
        const skipped = (estimate.channels?.unmatched || []).length;
        const detail = ` · ${plural(units, estimate.unit || kind.noun)}`
            + (estimate.confirm && skipped ? ` · ${skipped} without an image channel` : "");
        if (estimate.affordable === false) {
            return { disabled: true, credits: cost,
                     detail: `${detail} · you have ${creditCount(answer.available_credits)}` };
        }
        return { disabled: false, credits: cost, detail };
    }

    function paintLauncher() {
        if (!launcher) return;
        const answer = launcher.answer;
        if (launcher.step) {
            paintContext(launcher.step, answer);
            return;
        }
        KINDS.forEach((kind) => {
            const row = launcher.rows[kind.kind];
            if (!row) return;     // not a tool for this project's data
            if (launcher.starting) {
                row.button.disabled = true;
                return;
            }
            const state = kindState(kind, answer);
            row.card.hidden = Boolean(state.omit);
            row.button.disabled = Boolean(state.omit || state.disabled);
            row.cost.textContent = state.credits || "";
            row.cost.hidden = !state.credits;
            row.detail.textContent = state.credits ? state.detail : (state.detail || "");
            row.button.title = row.note.textContent;
        });
        const busy = Boolean(current && !current.done);
        (launcher.resumeRows || []).forEach((row) => {
            row.button.disabled = Boolean(launcher.starting) || busy || !aiAllowed();
            row.button.title = busy ? "An agent session is already running here." : "";
        });
        launcher.sections.forEach(({ section, kinds }) => {
            section.hidden = !kinds.some((k) => !launcher.rows[k].card.hidden);
        });
        launcher.none.hidden = launcher.sections.some(({ section }) => !section.hidden);
        const known = Boolean(answer && !answer.error && answer.available_credits !== undefined);
        launcher.balance.hidden = !known;
        launcher.balanceText.textContent = known ? `${creditCount(answer.available_credits)} credits available` : "";
        const short = known && Object.entries(launcher.rows).some(([kind, row]) => !row.card.hidden
            && ((answer.estimates || {})[kind] || {}).affordable === false);
        const page = short ? topUpOf(answer) : "";
        launcher.topUp.hidden = !page;
        launcher.topUp.title = page && answer.action_label ? String(answer.action_label) : "";
    }

    /** Where the balance answer says credits are added (`action_url`, or
     *  the older `top_up_url`): an https page, or "". */
    function topUpOf(answer) {
        const page = answer && (answer.action_url || answer.top_up_url);
        return typeof page === "string" && /^https:\/\//.test(page) ? page : "";
    }

    async function launch(kind, note = null) {
        if (!launcher || launcher.starting) return;
        if (kind.context && note === null) {
            askContext(kind);
            return;
        }
        launcher.starting = true;
        // A run the data only partly supports is the user's call (gating:
        // some markers have no image channel, and only the rest would be
        // gated). Their yes carries the estimate's own `start_options`.
        const mine = launcher;
        const confirm = ((mine.answer || {}).estimates || {})[kind.kind]?.confirm;
        let extra = {};
        if (confirm) {
            const ok = await askToProceed(confirm);
            if (mine !== launcher) return;
            if (!ok) {
                launcher.starting = false;
                return;
            }
            extra = confirm.start_options || {};
        }
        const row = launcher.rows[kind.kind];
        row.cost.hidden = true;
        row.detail.textContent = "Starting";
        paintLauncher();
        try {
            // A run launched here is watched here: the session mirrors into
            // this tab (named, since another tab may show the same project).
            const live = bridge();
            const viewId = live && typeof live.sessionId === "function" ? live.sessionId() : null;
            // An empty note is no note: the server makes no interpreter call.
            const text = String(note || "").trim();
            const run = await startRun({
                kind: kind.kind, project: datasource(),
                start_options: { ...(viewId ? { mirror: true, view_id: viewId } : { mirror: true }),
                                 ...extra },
                ...(text ? { context: text } : {}),
            });
            closeLauncher();
            showPending(run.run_id, text);
            watchStart(run.run_id);
        } catch (error) {
            if (launcher) launcher.starting = false;
            paintLauncher();
            toast(`${kind.label} did not start`, error);
        }
    }

    /** The estimate's `confirm` ({title, body, confirm}) as a yes/no: core's
     *  confirm dialog, or the browser's own where that is not loaded. */
    async function askToProceed(confirm) {
        const dialog = window.PlexoraConfirm;
        if (dialog && typeof dialog.ask === "function") {
            return Boolean(await dialog.ask({
                title: confirm.title, body: confirm.body,
                confirm: confirm.confirm || "Continue", cancel: "Cancel",
            }));
        }
        return typeof window.confirm === "function"
            ? window.confirm(`${confirm.title}\n\n${confirm.body}`) : false;
    }

    //: The longest note the server takes (ai.run_session `context`).
    const CONTEXT_MAX = 1000;

    /** A tool that takes a note about the sample (`kind.context`) asks for it
     *  first: the launcher's tools give way to one optional field, in the
     *  same card. Whatever is typed goes to the server as written -- a cheap
     *  model normalises it there (plexora/ai/context.py) -- and empty skips
     *  that call. Back returns to the tools; Enter starts, Shift+Enter is a
     *  new line. */
    function askContext(kind) {
        const mine = launcher;
        if (!mine || mine.step) return;
        const step = el("div", "plx-ai-context");
        step.dataset.kind = kind.kind;
        const input = el("textarea", "plx-ai-context-input");
        input.id = "plx_ai_context_input";
        input.rows = 3;
        input.maxLength = CONTEXT_MAX;
        input.placeholder = "e.g. \u201cThis is a melanoma skin sample.\u201d";
        input.setAttribute("aria-describedby", "plx_ai_context_help");
        const label = el("label", "plx-ai-context-label", "Add context");
        label.setAttribute("for", input.id);
        label.appendChild(el("span", "plx-ai-context-optional", "optional"));
        const help = el("p", "plx-ai-context-help", kind.context.help);
        help.id = "plx_ai_context_help";
        const actions = el("div", "plx-ai-context-actions");
        const back = button("plx-button plx-agent-button plx-ai-back", "Back");
        back.dataset.action = "ai-context-back";
        const note = el("p", "plx-ai-note plx-ai-context-note");
        const cost = el("span", "plx-ai-cost");
        const detail = el("span", "plx-ai-detail");
        note.append(cost, detail);
        const start = button("plx-button plx-agent-button plx-ai-go", kind.context.start);
        start.dataset.action = "ai-context-start";
        actions.append(back, note, start);
        step.append(label, input, help, actions);
        const go = () => launch(kind, input.value || "");
        start.addEventListener("click", go);
        back.addEventListener("click", () => leaveContext());
        input.addEventListener("keydown", (event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
                event.preventDefault?.();
                go();
            }
        });
        mine.toolsView.forEach((node) => { node.dataset.wasHidden = node.hidden ? "1" : ""; node.hidden = true; });
        mine.title.textContent = kind.name;
        mine.root.appendChild(step);
        mine.step = { kind, root: step, input, start, back, cost, detail };
        paintLauncher();
        input.focus?.();
    }

    function leaveContext() {
        const mine = launcher;
        if (!mine || !mine.step || mine.starting) return;
        const kind = mine.step.kind;
        mine.step.root.remove();
        mine.step = null;
        mine.title.textContent = "Plexora AI";
        mine.toolsView.forEach((node) => { node.hidden = node.dataset.wasHidden === "1"; });
        paintLauncher();
        mine.rows[kind.kind]?.button.focus?.();
    }

    /** The context step's estimate and Start button: the tool's own state. */
    function paintContext(step, answer) {
        const state = launcher.starting ? { disabled: true } : kindState(step.kind, answer);
        step.start.disabled = Boolean(state.omit || state.disabled);
        step.start.textContent = launcher.starting ? "Starting\u2026" : step.kind.context.start;
        step.input.disabled = Boolean(launcher.starting);
        step.back.disabled = Boolean(launcher.starting);
        step.cost.textContent = state.credits || "";
        step.cost.hidden = !state.credits;
        step.detail.textContent = state.credits ? state.detail : (launcher.starting ? "" : state.detail || "");
    }

    /** The corner card at once, before the session's first event (reading
     *  the note and loading the project take a few seconds): "AI agent
     *  starting", no Pause or Stop yet. The first event adopts it. */
    function showPending(runId, note) {
        if (!runId || (current && !current.done)) return;
        const session = attach(null);
        session.pending = String(runId);
        // The launcher asks for this tab to be mirrored into.
        session.attached = true;
        session.lastLine = note ? "Reading your note" : "Getting ready";
        const wait = "Available once the session has started.";
        session.els.pause.title = wait;
        session.els.stop.title = wait;
        render(session);
    }

    function dropPending(runId) {
        if (current && current.pending === runId && !current.done) detach(current);
    }

    /** Until the session's first event arrives: a run that ends before it
     *  has one (no licence on this machine, the gateway unreachable) says why. */
    function watchStart(runId, tries = 30) {
        if (!runId || typeof setTimeout !== "function") return;
        setTimeout(async () => {
            if (current && !current.done && !current.pending) return;
            let run = null;
            try {
                run = await aiFetch(`ai/v1/runs/${encodeURIComponent(runId)}`);
            } catch (error) {
                if (tries > 1) watchStart(runId, tries - 1);
                else dropPending(runId);
                return;
            }
            if (["failed", "paused", "stopped"].includes(run.status)) {
                dropPending(runId);
                toast("Plexora AI stopped", AI_REASONS[run.reason] || run.reason || run.status);
                return;
            }
            // The user filling in the set-up form takes as long as it takes:
            // the card stays while the run waits for it.
            const waiting = current && current.pending === runId && current.setupWaiting;
            if (waiting && run.status !== "done") watchStart(runId, tries);
            else if (tries > 1 && run.status !== "done") watchStart(runId, tries - 1);
            else dropPending(runId);
        }, 2000);
    }

    /** The launcher card, for the open project. Resolves once its estimate
     *  has been asked for (a probe waits on it). */
    //: The data modalities Plexora AI knows, and the tools each can be given
    //: to. A modality is detected from the open project (its reference
    //: image's modality, or a layer of it); only one with a tool its data can
    //: run is shown. A new tool is a KINDS entry plus its id here.
    const MODALITIES = [
        { id: "multiplex", label: "Multiplexed imaging", image: ["multiplex"], layers: [],
          kinds: ["gating", "contrast", "qc", "qc_gating"] },
        { id: "xenium", label: "Spatial transcriptomics", image: ["xenium_morphology"],
          layers: ["transcripts"], kinds: [] },
        { id: "visium", label: "Visium HD", image: [], layers: ["visium_bins", "visium_spots"], kinds: [] },
        { id: "he", label: "H&E and brightfield", image: ["he"], layers: [], kinds: [] },
    ];

    /** The open project's modalities: {image, layers:Set}, or null when the
     *  layer stack is not there to ask (then multiplexed imaging is assumed,
     *  and the gateway's estimate still leaves out what cannot run). */
    function projectModalities() {
        try {
            const list = window.__plexora?.layers?.layers?.() || [];
            if (!list.length) return null;
            const of = (layer) => layer?.spec?.modality || layer?.modality || "";
            const reference = list.find((layer) => layer.id === "__image__");
            return { image: of(reference), layers: new Set(list.map(of).filter(Boolean)) };
        } catch (error) {
            return null;
        }
    }

    /** The modalities detected here that have at least one tool. */
    function modalitiesHere() {
        const found = projectModalities();
        if (!found) return [MODALITIES[0]];
        return MODALITIES.filter((m) => m.kinds.length && (m.image.includes(found.image)
            || m.layers.some((name) => found.layers.has(name))));
    }

    function openLauncher() {
        if (launcher) return Promise.resolve(launcher);
        // A centred modal over the whole page, on a backdrop that closes it.
        const backdrop = el("div", "plx-ai-backdrop");
        const root = el("section", "plx-agent-panel plx-ai-launcher");
        root.setAttribute("role", "dialog");
        root.setAttribute("aria-modal", "true");
        root.setAttribute("aria-label", "Plexora AI");
        const head = el("header", "plx-agent-head plx-ai-head");
        const title = el("h2", "plx-ai-title", "Plexora AI");
        const hide = button("plx-ai-close", "", "Close");
        hide.dataset.action = "ai-close";
        head.append(title, hide);
        const intro = el("p", "plx-ai-intro",
            "AI-powered analysis tailored to your current data. "
            + "Review the estimated credit usage before starting any run.");
        // The sessions that stopped part-way (Plexora closed, a pause, a
        // failure): each offered back above the tools, which start afresh.
        // Filled once `ai/v1/resumable` answers; hidden while there is none.
        const resume = el("section", "plx-ai-resume");
        resume.appendChild(el("h3", "plx-ai-modality-name", "Continue where it stopped"));
        resume.hidden = true;
        root.append(head, intro, resume);
        const rows = {};
        const sections = [];
        const groups = modalitiesHere();
        groups.forEach((group) => {
            const section = el("section", "plx-ai-modality");
            section.dataset.modality = group.id;
            section.appendChild(el("h3", "plx-ai-modality-name", group.label));
            const kinds = KINDS.filter((kind) => group.kinds.includes(kind.kind));
            kinds.forEach((kind) => {
                const card = el("div", "plx-ai-tool");
                card.dataset.kind = kind.kind;
                const icon = el("span", "plx-ai-tool-icon");
                icon.dataset.icon = kind.kind;
                icon.setAttribute("aria-hidden", "true");
                const body = el("div", "plx-ai-tool-body");
                const go = button("plx-button plx-agent-button plx-ai-go", kind.label);
                go.dataset.action = `ai-${kind.kind}`;
                const note = el("p", "plx-ai-note");
                const cost = el("span", "plx-ai-cost");
                const detail = el("span", "plx-ai-detail");
                note.append(cost, detail);
                const row = el("div", "plx-ai-row");
                row.append(go, note);
                body.append(el("h4", "plx-ai-tool-name", kind.name), el("p", "plx-ai-tool-about", kind.about), row);
                card.append(icon, body);
                section.appendChild(card);
                go.addEventListener("click", () => launch(kind));
                rows[kind.kind] = { card, button: go, note, cost, detail };
            });
            root.appendChild(section);
            sections.push({ section, kinds: kinds.map((kind) => kind.kind) });
        });
        const none = el("p", "plx-ai-none", "No Plexora AI tools can run on the data loaded here yet.");
        const balance = el("p", "plx-ai-balance");
        const coin = el("span", "plx-ai-coin");
        coin.setAttribute("aria-hidden", "true");
        const balanceText = el("span", "plx-ai-balance-text");
        // The account's page for adding credits, when a run here costs more
        // than there is; coming back to the window asks for the balance again.
        const topUp = button("plx-button plx-agent-button plx-ai-go plx-ai-topup", "Add credits");
        topUp.dataset.action = "ai-top-up";
        topUp.hidden = true;
        topUp.addEventListener("click", () => openExternal(topUpOf(launcher && launcher.answer)));
        balance.append(coin, balanceText, topUp);
        balance.hidden = true;
        const chat = button("plx-button plx-agent-button", "Chat with Plexora AI");
        chat.dataset.action = "ai-chat";
        // Hidden while chat is (chatPanel.js `ENABLED`, owner 2026-11-23).
        chat.hidden = !window.PlexoraChatPanel?.enabled || !document.getElementById("openseadragon_wrapper");
        chat.addEventListener("click", () => {
            closeLauncher();
            window.PlexoraChatPanel?.open?.();
        });
        root.append(none, balance, chat);
        // What the context step hides while it is up (and puts back).
        const toolsView = [intro, resume, ...sections.map(({ section }) => section), none, balance, chat];
        hide.addEventListener("click", () => closeLauncher());
        backdrop.addEventListener("click", () => closeLauncher());
        const onKey = (event) => {
            if (event.key === "Escape") closeLauncher();
        };
        // Credits bought in the browser are in the gateway's balance at once;
        // coming back to this window asks again, so the launcher shows them.
        const onReturn = () => {
            if (document.visibilityState !== "hidden") askBalance(launcher);
        };
        if (typeof document.addEventListener === "function") {
            document.addEventListener("keydown", onKey);
            document.addEventListener("visibilitychange", onReturn);
        }
        if (typeof window.addEventListener === "function") window.addEventListener("focus", onReturn);
        document.body.append(backdrop, root);
        launcher = { root, backdrop, onKey, onReturn, rows, sections, groups, none, balance, balanceText, topUp,
                     title, toolsView, resume, resumeRows: [], resumable: null,
                     step: null, answer: null, asking: null, starting: false };
        syncLaunchChip();
        paintLauncher();
        const first = Object.values(rows).map((row) => row.button).find((b) => !b.disabled) || hide;
        first.focus?.();
        const mine = launcher;
        // Beside the estimate, not after it: neither waits for the other.
        askResumable(mine);
        return askBalance(mine).then(() => {
            if (mine === launcher) {
                // A tool that can start; else, when none can pay, Add credits.
                const ready = Object.values(mine.rows).find((row) => !row.card.hidden && !row.button.disabled);
                (ready ? ready.button : mine.topUp.hidden ? null : mine.topUp)?.focus?.();
            }
            return mine;
        });
    }

    /** GET /ai/v1/balance for the open project, painted into the launcher.
     *  One ask at a time; while it is out the launcher keeps what it shows,
     *  and an ask that fails after a good answer keeps that answer. */
    function askBalance(mine) {
        if (!mine || mine.starting) return Promise.resolve(mine);
        if (mine.asking) return mine.asking;
        if (!aiAllowed() || !datasource() || !Object.keys(mine.rows).length) return Promise.resolve(mine);
        mine.asking = aiFetch(`ai/v1/balance?project=${encodeURIComponent(datasource())}`)
            .then((answer) => { mine.answer = answer; })
            .catch((error) => {
                if (!mine.answer || mine.answer.error) mine.answer = { error: error.message || String(error) };
            })
            .then(() => {
                mine.asking = null;
                if (mine === launcher) paintLauncher();
                return mine;
            });
        return mine.asking;
    }

    /** GET /ai/v1/resumable for the open project: the sessions that stopped
     *  part-way, painted as the launcher's "Continue where it stopped". A
     *  failed ask offers nothing to resume and changes nothing else. */
    function askResumable(mine) {
        // A project no tool can run on (H&E only, say) has nothing to resume.
        if (!mine || !aiAllowed() || !datasource() || !Object.keys(mine.rows).length) {
            return Promise.resolve(mine);
        }
        return aiFetch(`ai/v1/resumable?project=${encodeURIComponent(datasource())}`)
            .then((answer) => { mine.resumable = Array.isArray(answer.resumable) ? answer.resumable : []; })
            .catch(() => { mine.resumable = []; })
            .then(() => {
                if (mine === launcher) paintResumable(mine);
                return mine;
            });
    }

    /** "12 min ago" from epoch seconds. */
    function ago(seconds) {
        const passed = Math.max(0, Date.now() / 1000 - Number(seconds || 0));
        if (!seconds || passed < 60) return "just now";
        if (passed < 3600) return `${Math.round(passed / 60)} min ago`;
        if (passed < 86400) return `${Math.round(passed / 3600)} h ago`;
        const days = Math.round(passed / 86400);
        return `${days} ${days === 1 ? "day" : "days"} ago`;
    }

    /** Why a session stopped, in a line: Plexora closing, a known code, or
     *  the reason itself (shortened; the full text is the card's title). */
    function stoppedBecause(entry) {
        const reason = String(entry.reason || "");
        if (entry.status === "interrupted") return "Plexora closed before it finished";
        if (AI_REASONS[reason]) return AI_REASONS[reason];
        if (!reason) return "It stopped before it finished";
        return reason.length > 90 ? `${reason.slice(0, 89)}…` : reason;
    }

    function paintResumable(mine) {
        const list = mine.resumable || [];
        mine.resumeRows.forEach((row) => row.card.remove());
        mine.resumeRows = list.map((entry) => {
            const kind = KINDS.find((k) => k.kind === entry.kind) || { name: entry.kind };
            const card = el("div", "plx-ai-tool plx-ai-resume-tool");
            card.dataset.kind = entry.kind;
            card.dataset.session = String(entry.session_id || "");
            const icon = el("span", "plx-ai-tool-icon");
            icon.dataset.icon = entry.kind;
            icon.setAttribute("aria-hidden", "true");
            const progress = entry.progress || {};
            const done = Number(progress.units_done) || 0;
            const total = Number(progress.units_total) || 0;
            const about = [total ? `${done} of ${total} steps done` : "", `stopped ${ago(entry.stopped_at)}`]
                .filter(Boolean).join(" · ");
            const go = button("plx-button plx-agent-button plx-ai-go", "Resume");
            go.dataset.action = "ai-resume-session";
            const note = el("p", "plx-ai-note");
            const detail = el("span", "plx-ai-detail", stoppedBecause(entry));
            note.appendChild(detail);
            note.title = String(entry.reason || "");
            const row = el("div", "plx-ai-row");
            row.append(go, note);
            const body = el("div", "plx-ai-tool-body");
            body.append(el("h4", "plx-ai-tool-name", kind.name), el("p", "plx-ai-tool-about", about), row);
            card.append(icon, body);
            mine.resume.appendChild(card);
            go.addEventListener("click", () => resumeSession(entry));
            return { card, button: go, entry };
        });
        // The context step hides the tools and puts back what was shown: an
        // answer arriving while it is up is put back with them.
        if (mine.step) mine.resume.dataset.wasHidden = list.length ? "" : "1";
        else mine.resume.hidden = !list.length;
        paintLauncher();
    }

    /** Resume a stopped session from the launcher: the same start as a
     *  paused card's Resume (`ai.run_session` with `resume_session`), shown
     *  in this tab like a new run. */
    async function resumeSession(entry) {
        if (!launcher || launcher.starting || !entry || !entry.resume) return;
        launcher.starting = true;
        paintLauncher();
        try {
            const live = bridge();
            const viewId = live && typeof live.sessionId === "function" ? live.sessionId() : null;
            const run = await startRun({ ...entry.resume,
                                         start_options: viewId ? { mirror: true, view_id: viewId } : { mirror: true } });
            closeLauncher();
            showPending(run.run_id, "");
            watchStart(run.run_id);
        } catch (error) {
            if (launcher) launcher.starting = false;
            paintLauncher();
            toast("Plexora AI did not resume", error);
        }
    }

    /** Minimize to the bar. Only the card's size: the agent and the
     *  viewer stay as they are. */
    function collapse(session) {
        if (session.collapsed) return;
        session.collapsed = true;
        session.root.hidden = true;
        session.bar.hidden = false;
        session.orb?.pause();
        if (!session.barOrb) {
            session.barOrb = mountOrb(session.els.barCanvas, orbState(session.phase), CHIP_ORB_SIZE);
        }
        if (session.paused) session.barOrb?.pause();
        else session.barOrb?.resume();
        session.els.barToggle.focus?.();
        render(session);
    }

    /** Back to the whole card -- never re-attaching the viewer. */
    function expand(session) {
        if (!session.collapsed) return;
        session.collapsed = false;
        session.root.hidden = false;
        session.bar.hidden = true;
        session.barOrb?.destroy();
        session.barOrb = null;
        if (!session.paused && !session.done) session.orb?.resume();
        if (!session.done) render(session);
    }

    function sidebarCollapsed() {
        const shell = document.getElementById("bodyDiv");
        return Boolean(shell && shell.classList && shell.classList.contains("sidebar-collapsed"));
    }

    /** The chip shows while the sidebar (and so the dock) is collapsed and
     *  an agent is still at work; it is the dock's stand-in, so a card
     *  mounted elsewhere never needs one. */
    function syncChip(session) {
        if (!session || !session.chip) return;
        const show = Boolean(session.dock) && !session.done && sidebarCollapsed();
        if (session.chip.hidden !== show) return;
        session.chip.hidden = !show;
        if (show) {
            session.chipOrb = session.chipOrb || mountOrb(session.els.chipCanvas, orbState(session.phase), CHIP_ORB_SIZE);
            if (session.paused) session.chipOrb?.pause();
            else session.chipOrb?.resume();
        } else {
            session.chipOrb?.destroy();
            session.chipOrb = null;
        }
    }

    function watchSidebar(session) {
        const shell = document.getElementById("bodyDiv");
        if (!shell || !session.dock || typeof MutationObserver !== "function") return;
        try {
            session.observer = new MutationObserver(() => syncChip(session));
            session.observer.observe(shell, { attributes: true, attributeFilter: ["class"] });
        } catch (error) {
            session.observer = null;
        }
    }

    /** The chip opens the sidebar (the same toggle as its expand button)
     *  and the card in it. */
    function openFromChip(session) {
        if (sidebarCollapsed()) document.getElementById("sidebar_expand_button")?.click?.();
        expand(session);
        syncChip(session);
    }

    // -- talking to the session ------------------------------------------------------

    async function control(session, action, extra = {}) {
        const target = session.control && session.control.url;
        if (!target) throw new Error("this session did not say where to send that");
        const response = await fetch(url(target), {
            method: "POST",
            credentials: "same-origin",
            headers: { "Accept": "application/json", "Content-Type": "application/json" },
            body: JSON.stringify({ action, datasource: datasource(), ...extra }),
        });
        if (!response.ok) throw new Error(`the session did not accept "${action}" (HTTP ${response.status})`);
        return response.json().catch(() => ({}));
    }

    async function togglePause(session) {
        if (session.done || session.stopping) return;
        const action = session.paused ? "resume" : "pause";
        const was = session.paused;
        // Optimistic: the click is the answer the user needs; the `control`
        // event that follows confirms it (and a second tab follows too).
        session.paused = !was;
        render(session);
        try {
            await control(session, action);
        } catch (error) {
            session.paused = was;
            render(session);
            toast(was ? "The agent did not resume" : "The agent did not pause", error);
        }
    }

    async function stopSession(session) {
        if (session.done || session.stopping) return;
        session.stopping = true;
        render(session);
        try {
            await control(session, "stop");
        } catch (error) {
            session.stopping = false;
            render(session);
            toast("The agent did not stop", error);
            return;
        }
        // At once, not after the route's `finished`: the agent's next call is
        // when it hears about the stop, and the viewer is the user's again now.
        restoreViewer("stopped");
    }

    /** "Continue in background": the run goes on, the viewer is the user's
     *  again and the card minimizes. The view is put back once the server
     *  has switched the mirror off, so no later command takes it again. */
    async function detachViewer(session) {
        if (session.done || session.stopping || session.switching || !session.attached) return;
        session.switching = true;
        session.attached = false;
        collapse(session);
        try {
            await control(session, "detach_viewer");
        } catch (error) {
            session.attached = true;
            session.switching = false;
            expand(session);
            render(session);
            toast("The viewer could not be given back", error);
            return;
        }
        session.switching = false;
        render(session);
        restoreViewer("detached");
    }

    /** "Watch in viewer": mirror into this tab again. The server replays
     *  the packet the agent is on -- for a dataset run, its newest look at
     *  the image this tab is on (`project`); the card stays the size it is.
     *  `again`: the mirror is on this tab already and is pointed at the
     *  image the tab has since moved to (a dataset run follows the tab). */
    async function attachViewer(session, again = false) {
        if (session.done || session.stopping || session.switching || (session.attached && !again)) return;
        const live = bridge();
        const viewId = live && typeof live.sessionId === "function" ? live.sessionId() : null;
        if (!viewId) {
            toast("This tab cannot show the agent yet", "the viewer is still connecting; try again in a moment");
            return;
        }
        const was = session.attached;
        session.switching = true;
        session.attached = true;
        session.viewId = viewId;
        render(session);
        try {
            await control(session, "attach_viewer", { view_id: viewId, project: datasource() });
        } catch (error) {
            session.attached = was;
            session.switching = false;
            render(session);
            toast("The agent could not be shown here", error);
            return;
        }
        session.switching = false;
        render(session);
    }

    /** A tab opened to watch: mirror the run on its card into it, once. */
    async function ensureWatch() {
        const session = current;
        if (!wanting || !session || session.done || session.pending || !session.control || watchedFor === session.id) return;
        watchedFor = session.id;
        const viewId = await bridgeId();
        if (!viewId || current !== session || session.done) { watchedFor = null; return; }
        if (!WATCH) wanting = false;
        if (session.collapsed) expand(session);
        if (!(session.attached && session.viewId === viewId)) await attachViewer(session, true);
    }

    /** In a frame: the page around it is told the view is up and how each image of the run stands. */
    function tellAround() {
        if (!WATCH) return;
        const dataset = current && current.datasetProgress;
        window.parent.postMessage({ type: "plexora:watch", project: datasource(), card: Boolean(current), done: Boolean(current && current.done),
            images: (dataset && dataset.images) || null }, window.location.origin);
    }

    /** The first open limit question, or nothing. Answered here or by the
     *  agent (`limit_answered`); both close it. */
    function showLimit(session) {
        const { els } = session;
        const item = (session.pendingLimits || [])[0];
        els.limit.hidden = !item || session.done;
        if (!item || session.done) return;
        els.limitText.textContent = `${item.label || item.marker} has used ${item.words}, and the evidence still `
            + "says to keep looking. Keep going, or stop and flag it for manual review?";
    }

    async function answerLimit(session, decision) {
        const item = (session.pendingLimits || [])[0];
        if (!item || session.answeringLimit) return;
        const { els } = session;
        session.answeringLimit = true;
        els.limitGo.disabled = true;
        els.limitStop.disabled = true;
        try {
            await control(session, "limit", { marker: item.marker, decision });
            session.pendingLimits = (session.pendingLimits || []).filter((p) => p.marker !== item.marker);
        } catch (error) {
            toast("The agent did not take the answer", error);
        } finally {
            session.answeringLimit = false;
            els.limitGo.disabled = false;
            els.limitStop.disabled = false;
            showLimit(session);
        }
    }

    function restoreViewer(reason) {
        const live = bridge();
        if (!live || typeof live.restore !== "function") return null;
        return Promise.resolve().then(() => live.restore({ reason })).catch((error) => {
            console.error("agentPanel: the viewer could not be given back", error);
        });
    }

    function enlarge(session) {
        const shown = session.evidence;
        const live = bridge();
        if (!shown || !live || typeof live.showEvidence !== "function") return;
        try {
            live.showEvidence({ src: shown.src, caption: shown.caption, title: shown.title || "From your agent" });
        } catch (error) {
            toast("That image could not be opened", error);
        }
    }

    // -- the setup question --------------------------------------------------------

    function thisTab(viewId) {
        if (!viewId) return true;
        const live = bridge();
        const mine = live && typeof live.sessionId === "function" ? live.sessionId() : null;
        return !mine || mine === viewId;
    }

    /**
     * Ask the user what the session is waiting on, in the requirements modal
     * every tool uses. Through `collect`, not `require`: `require` resolves
     * without asking for `features`, which the project always counts as
     * answered -- the question here is "are these the right values", and it
     * has to be put.
     */
    async function openSetup(needs) {
        const requirements = window.PlexoraRequirements;
        if (!requirements || typeof requirements.collect !== "function") return false;
        const ds = datasource();
        const tool = needs.tool || "gating";
        const keys = Array.isArray(needs.keys) && needs.keys.length ? needs.keys : ["features"];
        let payload = null;
        try {
            const response = await fetch(url(`${encodeURIComponent(ds)}/tools/${encodeURIComponent(tool)}/requirements`),
                { credentials: "same-origin" });
            payload = await response.json();
        } catch (error) {
            payload = null;
        }
        const names = (list) => (Array.isArray(list) ? list : []).some((row) => row && keys.includes(row.key));
        let form;
        if (payload && payload.success !== false && (names(payload.missing) || names(payload.confirm))) {
            form = payload;
        } else {
            form = Object.assign({}, payload || {}, {
                missing: (payload && Array.isArray(payload.missing)) ? payload.missing : [],
                confirm: (Array.isArray(needs.requirements) ? needs.requirements : [])
                    .map((row) => Object.assign({}, row, { optional: false })),
                optional: [],
            });
            delete form.success;
        }
        return requirements.collect(ds, form);
    }

    // -- the events --------------------------------------------------------------

    /** Pass a dataset run's progress on to the page (see the header): the
     *  dataset chip, its grid and gating's pill read it, not the session
     *  events. `done` once the run is over, so they clear. */
    function announceDataset(session, done) {
        if (typeof window.dispatchEvent !== "function" || typeof CustomEvent !== "function") return;
        try {
            window.dispatchEvent(new CustomEvent("plexora:agent-dataset-progress", { detail: {
                session_id: session.id, dataset_progress: session.datasetProgress || null, done: Boolean(done),
            } }));
        } catch (error) {
            console.error("agentPanel: the dataset's progress could not be passed on", error);
        }
    }

    function adoptProgress(session, payload) {
        let progress = payload.progress && typeof payload.progress === "object" ? payload.progress : null;
        // Taken under the session's lock (`progress.at`): with several looks
        // out, an older count can arrive after a newer one -- it is not shown.
        const at = progress ? Number(progress.at) : NaN;
        if (progress && Number.isFinite(at)) {
            if (at < session.progressAt) progress = null;
            else session.progressAt = at;
        }
        if (progress) {
            session.progress = progress;
            // Nothing out on the server: a look whose answer this tab never
            // heard of (an event dropped) leaves the list too.
            if (Number(progress.in_flight) === 0 && session.inFlight.size) session.inFlight.clear();
            // QC's own shortcut, kept beside `progress` the way `phase` and
            // `subject` already are: the bulk pass's stage, while it runs
            // (`progress.bulk`, QC's engine folding `bulk_progress` in).
            if (progress.bulk && typeof progress.bulk === "object") session.bulk = progress.bulk;
        }
        // A dataset run's images: on its progress, or the whole of its own
        // `dataset_progress` event.
        const dataset = (progress && progress.dataset_progress) || payload.dataset_progress;
        if (dataset && typeof dataset === "object") {
            session.datasetProgress = dataset;
            announceDataset(session, false);
        }
    }

    function adoptPhase(session, payload) {
        if (payload.phase && PHASES[payload.phase]) session.phase = payload.phase;
    }

    function summaryLine(summary, reason) {
        const s = summary || {};
        // A workflow that words its own summary (QC) says it; gating's
        // buckets are read below.
        if (typeof s.text === "string" && s.text) {
            const ended = (ENDINGS[reason] || {}).note;
            return ended ? `${s.text} · ${ended}` : s.text;
        }
        const n = (key) => Number(s[key]) || 0;
        const parts = [];
        if (n("units_total")) parts.push(plural(n("units_total"), "marker"));
        // The server's buckets overlap on purpose (engine.summary_of):
        // `accepted` includes the low-confidence ones, and `empty` (a gate
        // written at the maximum) includes the `failed` stains.
        if (n("accepted")) {
            parts.push(n("accepted_low_confidence")
                ? `${n("accepted")} accepted (${n("accepted_low_confidence")} low confidence)`
                : `${n("accepted")} accepted`);
        }
        if (n("review")) parts.push(`${n("review")} ${n("review") === 1 ? "needs" : "need"} review`);
        const noPositives = Math.max(0, n("empty") - n("failed"));
        if (noPositives) parts.push(`${noPositives} no positive cells`);
        if (n("failed")) parts.push(plural(n("failed"), "failed stain"));
        if (n("skipped")) parts.push(`${n("skipped")} skipped`);
        if (n("written")) parts.push(`${plural(n("written"), "gate")} written`);
        if (n("replayed")) parts.push(`${plural(n("replayed"), "earlier answer")} reused`);
        const note = (ENDINGS[reason] || {}).note;
        if (note) parts.push(note);
        return parts.join(" · ") || "Finished";
    }

    /** `{src, caption, title}` for the first usable entry of an event's
     *  `evidence` list, or null. Only an artifact id is taken (the captures
     *  route on this server), never a URL an event names. */
    function firstEvidence(list) {
        if (!Array.isArray(list)) return null;
        const usable = list.filter((item) => item && item.artifact_id !== undefined
            && item.artifact_id !== null && /^[\w.-]+$/.test(String(item.artifact_id)));
        if (!usable.length) return null;
        const item = usable[0];
        const more = usable.length > 1 ? ` (+${usable.length - 1} more)` : "";
        return {
            src: url(`agent/v1/captures/${encodeURIComponent(String(item.artifact_id))}`),
            caption: `${item.caption ? String(item.caption) : ""}${more}`,
            title: item.title ? String(item.title) : "",
        };
    }

    function setEvidence(session, args) {
        session.evidence = { src: String(args.src), caption: args.caption ? String(args.caption) : "",
                             title: args.title ? String(args.title) : "" };
        const { els } = session;
        if (els.thumb.getAttribute("src") !== session.evidence.src) els.thumb.src = session.evidence.src;
        els.thumb.alt = session.evidence.caption || "The agent's latest evidence";
        type(els.caption, session.evidence.caption || session.evidence.title);
        els.caption.title = session.evidence.caption || "";
        els.evidence.hidden = false;
    }

    //: One per server event (autogate schemas.SESSION_EVENTS).
    const HANDLERS = {
        started(session, payload) {
            adoptPhase(session, payload);
            adoptProgress(session, payload);
            session.viewId = payload.view_id || session.viewId;
            // Attached only when the session mirrors into THIS tab (another
            // tab may show the same project).
            session.attached = (payload.viewer_attached === undefined || Boolean(payload.viewer_attached))
                && Boolean(payload.view_id) && thisTab(payload.view_id);
            session.lastLine = "";
            // QC's bulk pass (the scan, the detectors, the checks) runs as
            // this job, well before the first packet; kept for a probe, and
            // so a reloaded tab's first "started" has it too.
            if (payload.job_id) session.job = String(payload.job_id);
            // The workflow's own words (unit noun, outcomes, finish tool),
            // when it sends them; gating's constants otherwise.
            if (payload.labels && typeof payload.labels === "object") session.labels = payload.labels;
        },
        control(session, payload) {
            if (payload.paused !== undefined) session.paused = Boolean(payload.paused);
            if (payload.view_id) session.viewId = String(payload.view_id);
            if (payload.viewer_attached !== undefined) {
                // Every tab on the project hears this; only the one it names
                // is being mirrored into.
                const named = payload.view_id || session.viewId;
                session.attached = Boolean(payload.viewer_attached) && Boolean(named) && thisTab(named);
            }
        },
        issued(session, payload) {
            adoptPhase(session, payload);
            // One packet at a time (the server's count says so, or says
            // nothing): this one replaces whatever the list held.
            const out = Number(payload.progress && payload.progress.in_flight);
            if (!(out > 1)) session.inFlight.clear();
            const tracked = flightAdd(session, payload);
            adoptProgress(session, payload);
            if (tracked) {
                syncHeadline(session);
            } else {
                session.narration = payload.narration ? String(payload.narration) : "";
                const subject = payload.subject || payload.marker
                    || (Array.isArray(payload.markers) ? payload.markers.join(", ") : "");
                session.subject = subject ? String(subject) : "";
            }
            // The exact pictures the model was sent (`evidence`, a list of
            // `{artifact_id, caption, title, width, height}`), served by the
            // captures route -- shown whether or not a viewer is mirrored.
            // With several out, the headline's: a picture per lane would
            // reload the thumbnail at every packet.
            const shown = firstEvidence(payload.evidence);
            const headline = oldestFlight(session);
            if (shown && (!tracked || !session.evidence || (headline && headline.id === String(payload.packet_id)))) {
                setEvidence(session, shown);
            }
        },
        ai_retry(session, payload) {
            const entry = payload.packet_id !== undefined && payload.packet_id !== null
                ? session.inFlight.get(String(payload.packet_id)) : null;
            const why = payload.code === "rate_limited" || payload.code === "provider_rate_limited"
                ? "busy, asking again" : "connection dropped, asking again";
            if (entry) entry.status = why;
        },
        ai_reissued(session, payload) {
            flightDrop(session, payload.packet_id);
            syncHeadline(session);
        },
        ai_cut(session, payload) {
            flightDrop(session, payload.packet_id);
            syncHeadline(session);
        },
        phase(session, payload) {
            adoptPhase(session, payload);
            // The bulk pass's own throttled progress rides a `phase` event
            // too (bulk.py's `_progress_announcer`); a plain phase change
            // (gating's, or QC's between packets) carries no `progress` and
            // `adoptProgress` is a no-op for it.
            adoptProgress(session, payload);
        },
        answered(session, payload) {
            adoptPhase(session, payload);
            // Its own look leaves the list, whichever order answers come in.
            flightDrop(session, payload.packet_id);
            // The units this answer closed ride on it (`closed`, each what a
            // `unit_closed` event carries): one event per answer, not per unit.
            if (Array.isArray(payload.closed)) {
                for (const unit of payload.closed) {
                    if (unit && typeof unit === "object") closeLine(session, unit);
                }
            }
            adoptProgress(session, payload);
            if (payload.narration) session.narration = String(payload.narration);
            syncHeadline(session);
        },
        // A dataset run's images moved on (one started, one finished): sent
        // to a tab on every image of the run, so this card may be the
        // first this tab shows of it.
        dataset_progress(session, payload) {
            adoptProgress(session, payload);
        },
        // A contrast check settled how bright some markers are drawn: one
        // line, and the viewer's own channels follow (gatingAgentBridge.js).
        display(session, payload) {
            const chosen = payload.chosen && typeof payload.chosen === "object"
                ? Object.keys(payload.chosen) : [];
            if (chosen.length) {
                session.lastLine = chosen.length === 1
                    ? `Contrast set for ${chosen[0]}`
                    : `Contrast set for ${chosen.length} markers`;
            }
        },
        unit_closed(session, payload) {
            closeLine(session, payload);
            // A server that still sends this event on its own: counted here.
            // The units an `answered` carries are not -- its progress is the
            // server's own count, taken under the session's lock, and adding
            // to it as well counted some twice when answers crossed.
            if (session.progress && Number.isFinite(Number(session.progress.units_done))) {
                session.progress = Object.assign({}, session.progress, {
                    units_done: Math.min(Number(session.progress.units_total) || Infinity,
                                         Number(session.progress.units_done) + 1),
                });
            }
        },
        limit_reached(session, payload) {
            adoptPhase(session, payload);
            // `unit` is what the control route is told (a workflow's unit
            // key); `label` what the user reads. Gating sends the marker.
            const marker = payload.unit ? String(payload.unit)
                : (payload.marker ? String(payload.marker) : "A marker");
            const label = payload.label ? String(payload.label) : marker;
            session.pendingLimits = session.pendingLimits || [];
            if (!session.pendingLimits.some((item) => item.marker === marker)) {
                session.pendingLimits.push({ marker, label, words: String(payload.words || "its allowance") });
            }
            session.narration = payload.label
                ? `${label} needs more looks before it can be decided.`
                : `${marker} needs more looks before its gate can be trusted.`;
            showLimit(session);
        },
        limit_answered(session, payload) {
            const answers = payload.answers && typeof payload.answers === "object" ? payload.answers : {};
            session.pendingLimits = (session.pendingLimits || []).filter((item) => !(item.marker in answers));
            showLimit(session);
        },
        needs_setup(session, payload) {
            session.phase = "planning";
            // A session that waits on the whole set-up form (`setup: wait`)
            // names what it waits on; one asking only for the matrix does not.
            const labels = Array.isArray(payload.needs?.labels) ? payload.needs.labels.map(String) : [];
            session.lastLine = labels.length
                ? `Waiting for you: finish the set-up (${labels.join(", ")})`
                : "Waiting for you: which values to gate on";
            if (payload.message) session.els.progress.title = String(payload.message);
            if (!thisTab(payload.view_id)) return;
            if (session.setupOpen) return;
            session.setupOpen = true;
            Promise.resolve().then(() => openSetup(payload.needs || {})).then((finished) => {
                // Dismissed: the run keeps waiting, and says how to go on.
                if (finished === false && !session.done) {
                    session.lastLine = "Set-up not finished: open Thresholding to finish it, or Stop";
                    render(session);
                }
            }).catch((error) => {
                toast("The setup question could not be opened", error);
            }).finally(() => { session.setupOpen = false; });
        },
        finished(session, payload) {
            if (session.done) return;
            const reason = payload.reason || "closed";
            const ending = ENDINGS[reason] || ENDINGS.closed;
            session.done = true;
            session.paused = false;
            session.stopping = false;
            session.subject = "";
            session.inFlight.clear();
            renderFlight(session);
            if (session.collapsed) expand(session);
            const { els } = session;
            session.root.classList.remove("is-active", "is-paused");
            session.root.dataset.phase = "done";
            type(els.phaseName, ending.label);
            stopTyping(els.subject);
            stopTyping(els.progress);
            els.subject.hidden = true;
            const line = summaryLine(payload.summary, reason);
            type(els.summary, line);
            els.live.textContent = `${ending.label}. ${line}`;
            els.summary.hidden = false;
            els.progress.hidden = true;
            const written = Number(payload.summary && payload.summary.written) || 0;
            const finishTool = session.labels && session.labels.finish_tool;
            els.hint.textContent = finishTool
                ? `The agent can undo them: ${finishTool}(action="rollback")` : ROLLBACK_HINT;
            els.hint.hidden = !(written > 0 && reason !== "rolled_back");
            // A stop the session made itself says why, and what to do next
            // (gates on the old values to clear, a set-up to fix).
            if (payload.message && reason !== "stopped" && ENDINGS[reason]) {
                els.hint.textContent = String(payload.message);
                els.hint.hidden = false;
                els.live.textContent = `${ending.label}. ${String(payload.message)}`;
            }
            els.pause.hidden = true;
            els.stop.hidden = true;
            els.viewer.hidden = true;
            els.toggle.hidden = true;
            els.barWatch.hidden = true;
            els.close.hidden = false;
            session.orb?.pause();
            syncChip(session);
            restoreViewer(reason);
            // The dataset chip's "3 gating" and the grid's badges go with it.
            if (session.datasetProgress) announceDataset(session, true);
        },
        ai_run(session, payload) {
            session.aiRun = { run_id: payload.run_id, quote_credits: payload.quote_credits, kind: payload.kind };
            if (payload.resumed) {
                session.aiPause = null;
                // What the session spent before this resume: the line goes on
                // from its total, not from zero.
                if (payload.usage && typeof payload.usage === "object") session.aiUsage = payload.usage;
                showCredit(session);
            }
        },
        ai_context(session, payload) {
            session.aiContext = { interpretation: payload.interpretation, units: payload.units };
        },
        ai_usage(session, payload) {
            if (!session.aiRun) session.aiRun = { run_id: payload.run_id, kind: payload.kind };
            if (payload.usage && typeof payload.usage === "object") session.aiUsage = payload.usage;
        },
        ai_paused(session, payload) {
            if (payload.usage && typeof payload.usage === "object") session.aiUsage = payload.usage;
            session.aiPause = pauseOf(payload, payload.reason, payload.message);
            showCredit(session);
        },
        ai_finished(session, payload) {
            if (payload.usage && typeof payload.usage === "object") session.aiUsage = payload.usage;
            // A run that failed with its session still open (a gateway error
            // that is not about credit): the same card, worded for it.
            if (payload.status === "failed" && !session.done) {
                session.aiPause = pauseOf(payload, payload.reason || "gateway_error", payload.reason);
                showCredit(session);
            }
        },
        report(session, payload) {
            const paths = Array.isArray(payload.paths) ? payload.paths.map(String) : [];
            const line = session.els.report;
            line.textContent = "Report written";
            line.title = paths.join("\n");
            line.hidden = false;
        },
    };

    function handle(payload) {
        const handler = HANDLERS[payload.event];
        if (!handler) return;
        let session = current;
        const ending = payload.event === "finished" || payload.event === "report" || payload.event === "ai_finished";
        if (session && session.pending && !session.done && !ending) {
            // The card put up at launch becomes this session's.
            session.id = payload.session_id;
            session.pending = null;
            session.els.pause.title = "";
            session.els.stop.title = STOP_TITLE;
        }
        if (!session || session.id !== payload.session_id) {
            // A reloaded tab missed `started`: the first live event attaches.
            // An ending for a session this tab never showed is not news.
            if (payload.event === "finished" || payload.event === "report" || payload.event === "ai_finished") return;
            session = attach(payload.session_id);
        } else if (payload.event === "started" && session.done) {
            session = attach(payload.session_id);
        }
        if (payload.control && typeof payload.control === "object") session.control = payload.control;
        if (session.done && (payload.event === "ai_finished" || payload.event === "ai_usage")) {
            // The run's own last word comes after the session's `finished` (a
            // stop is told at once; the calls out settle after): the spend
            // line still takes it, so the card shows what the run cost.
            if (payload.usage && typeof payload.usage === "object") session.aiUsage = payload.usage;
            const spent = usageLine(session);
            session.els.usage.hidden = !spent;
            if (spent && session.els.usage.textContent !== spent) session.els.usage.textContent = spent;
            return;
        }
        if (session.done && payload.event !== "finished" && payload.event !== "report") return;
        handler(session, payload);
        if (!session.done) render(session);
        ensureWatch();
        tellAround();
    }

    /** This tab's viewer session id, once the bridge has one: it registers
     *  after the viewer has booted, which can be after a reload's card is
     *  back. Null if it never does (no bridge, or it was refused). */
    async function bridgeId(tries = 40) {
        for (let attempt = 0; attempt < tries; attempt += 1) {
            const live = bridge();
            const id = live && typeof live.sessionId === "function" ? live.sessionId() : null;
            if (id) return String(id);
            if (!live || typeof setTimeout !== "function") return null;
            await new Promise((resolve) => setTimeout(resolve, 250));
        }
        return null;
    }

    /** A dataset run's mirror follows the tab (`mirror.follow: "tab"`): this
     *  tab was mirrored into and has moved to another image of the run (the
     *  bridge kept its viewer session across the move), so the mirror is
     *  pointed at the image it is on now, and the server shows that image's
     *  newest look here. Quiet: a tab the mirror was not on is left alone. */
    async function followTab(session, live) {
        const mirror = live.mirror && typeof live.mirror === "object" ? live.mirror : {};
        if (mirror.follow !== "tab" || !live.viewer_attached || !live.view_id) return false;
        const viewId = await bridgeId();
        if (!viewId || viewId !== String(live.view_id) || current !== session || session.done) return false;
        await attachViewer(session, true);
        return true;
    }

    /** A reloaded tab missed `started`, and the session may say nothing for
     *  a while (a model call): a run already going on this project has its
     *  card put back now, from the run's `session` snapshot. The next live
     *  event carries on from it. A dataset run counts on every image it
     *  gates (`session.images`): its row names only the one it started from. */
    async function reattachRunning() {
        if (current || !aiAllowed() || !datasource()) return null;
        const here = datasource();
        try {
            const list = await aiFetch("ai/v1/runs?limit=10");
            const going = (list.runs || []).filter((r) => r.status === "running" && r.session_id);
            // This image's own run first; then the others, each asked for
            // its session to see whether it gates this image too.
            const rows = going.filter((r) => r.project === here).concat(going.filter((r) => r.project !== here));
            // A live event may put this run's card up while these are asked
            // (the bridge starts polling once the viewer has booted): that
            // card is kept, and still follows; another run's ends this.
            const other = (id) => Boolean(current && (current.id !== id || current.done));
            for (const row of rows) {
                if (other(String(row.session_id))) return null;
                let run;
                try {
                    run = await aiFetch(`ai/v1/runs/${encodeURIComponent(row.run_id)}`);
                } catch (error) {
                    continue;
                }
                const live = run && run.session;
                if (!live || live.stopped) continue;
                const images = Array.isArray(live.images) ? live.images.map(String) : [];
                if (row.project !== here && !images.includes(here)) continue;
                const id = String(live.session_id);
                if (other(id)) return null;
                if (!current) {
                    handle({ session_id: id, event: "started", control: live.control,
                             phase: live.phase, progress: live.progress });
                    handle({ session_id: id, event: "control", paused: Boolean(live.paused),
                             ...(live.viewer_attached !== undefined ? { viewer_attached: Boolean(live.viewer_attached) } : {}),
                             ...(live.view_id ? { view_id: String(live.view_id) } : {}) });
                    // Every look out now, not just the next one to be issued.
                    if (current && current.id === id) seedFlight(current, live.in_flight);
                }
                handle({ session_id: id, event: "ai_run", run_id: row.run_id, kind: row.kind });
                if (current) await followTab(current, live);
                return id;
            }
            return null;
        } catch (error) {
            return null;    // nothing to put back; the next event still attaches
        }
    }

    //: A run's own events before its session exists: the harness collecting
    //: the set-up (plexora/ai/harness/decision.py `_collect_setup`). Only the
    //: tab whose pending card launched the run takes them, by run id.
    const RUN_HANDLERS = {
        ai_setup(session, payload) {
            const needs = payload.setup && typeof payload.setup === "object" ? payload.setup : {};
            const labels = Array.isArray(needs.labels) ? needs.labels.map(String) : [];
            session.setupWaiting = true;
            session.lastLine = labels.length
                ? `Waiting for you: finish the set-up (${labels.join(", ")})`
                : "Waiting for you: finish the set-up";
            if (payload.message) session.els.progress.title = String(payload.message);
            // The run says it again every few seconds (in case this card was
            // not up yet): once the form is up, or answered, that is noise.
            if (session.setupOpen || session.setupAnswered) return;
            session.setupOpen = true;
            const runId = session.pending;
            Promise.resolve().then(() => openSetup(needs)).then((finished) => {
                if (finished) session.setupAnswered = true;
                // Closed unfinished: nothing was started, quoted or asked of a
                // model, so the run is stopped rather than left waiting.
                if (finished === false && current === session && session.pending === runId) {
                    stopPendingRun(runId);
                }
            }).catch((error) => {
                toast("The setup question could not be opened", error);
            }).finally(() => { session.setupOpen = false; });
        },
        ai_setup_done(session) {
            session.setupWaiting = false;
            session.lastLine = "Getting ready";
        },
    };

    async function stopPendingRun(runId) {
        try {
            await aiFetch(`ai/v1/runs/${encodeURIComponent(runId)}/control`, {
                method: "POST", body: JSON.stringify({ action: "stop" }) });
        } catch (error) {
            toast("Plexora AI could not be stopped", error);
            return;
        }
        // `watchStart` says why once the run has ended ("the set-up was not
        // finished, so nothing was started").
        dropPending(runId);
    }

    function onEvent(event) {
        const detail = (event && event.detail) || {};
        if (!String(detail.kind || "").endsWith(".session")) return;
        const payload = detail.payload || {};
        if (!payload.session_id && RUN_HANDLERS[payload.event]) {
            const session = current;
            if (session && !session.done && session.pending
                && session.pending === String(payload.run_id || "")) {
                RUN_HANDLERS[payload.event](session, payload);
                render(session);
            }
            return;
        }
        if (!payload.session_id || !payload.event) return;
        try {
            handle(payload);
        } catch (error) {
            console.error("agentPanel: could not take on", payload.event, error);
        }
    }

    if (typeof window.addEventListener === "function") {
        window.addEventListener("plexora:agent-state-changed", onEvent);
    }
    // The header sparkle, once the page (and its licence hint) is in place,
    // and the card of a run this tab was showing before a reload.
    const boot = () => {
        syncLaunchChip();
        reattachRunning();
        if (WATCH) Promise.resolve(window.__plexoraReady).then(tellAround, tellAround);
    };
    try {
        if (document.readyState === "loading" && typeof document.addEventListener === "function") {
            document.addEventListener("DOMContentLoaded", boot);
        } else {
            boot();
        }
    } catch (error) {
        console.error("agentPanel: the Plexora AI button could not be set up", error);
    }

    return {
        /** Whether a live (not finished) session card is up -- the bridge's
         *  question before it routes evidence here. */
        isAttached: () => Boolean(current && !current.done),
        /** The latest evidence, in place: `{src, caption, title, subject, kind}`. */
        showEvidence(args = {}) {
            const session = current;
            if (!session || session.done || !args.src) return false;
            setEvidence(session, args);
            if (args.subject && !session.subject) {
                session.subject = String(args.subject);
                render(session);
            }
            return true;
        },
        /** The session on screen (for a probe): `{id, phase, paused, done,
         *  collapsed, attached, job, bulk}` -- `job` and `bulk` are QC's (the
         *  bulk pass's job id, and its latest stage while it runs). */
        current: () => (current ? { id: current.id, phase: current.phase, paused: current.paused,
                                    done: current.done, collapsed: current.collapsed,
                                    attached: current.attached, job: current.job, bulk: current.bulk } : null),
        PHASES,
        OUTCOMES,
        /** The Plexora AI launcher for the open project (resolves once its
         *  estimate has been asked for). */
        openLauncher,
        closeLauncher,
        /** The launcher on screen (for a probe): `{buttons: {gating, qc}}`
         *  as `{disabled, note, label}`, the balance line; or null. */
        launcher: () => (launcher ? {
            buttons: Object.fromEntries(Object.entries(launcher.rows).filter(([, r]) => !r.card.hidden)
                .map(([k, r]) => [k, { disabled: r.button.disabled, note: r.note.textContent,
                                       label: r.button.textContent }])),
            balance: launcher.balance.hidden ? "" : launcher.balanceText.textContent,
            topUp: launcher.topUp.hidden ? null : { label: launcher.topUp.textContent, title: launcher.topUp.title },
            modalities: launcher.sections.filter(({ section }) => !section.hidden).map(({ section }) => section.dataset.modality),
            empty: !launcher.none.hidden,
            modal: launcher.root.parentNode === document.body && launcher.backdrop.parentNode === document.body,
            title: launcher.title.textContent,
            context: launcher.step ? {
                kind: launcher.step.kind.kind, start: launcher.step.start.textContent,
                disabled: launcher.step.start.disabled, note: launcher.step.cost.textContent + launcher.step.detail.textContent,
                placeholder: launcher.step.input.placeholder, help: launcher.step.root.children[2].textContent,
                toolsHidden: launcher.toolsView.every((node) => node.hidden),
            } : null,
        } : null),
        syncLaunchChip,
        /** Show the run on this image in this tab, now or once its card is up. */
        watch() {
            wanting = true;
            watchedFor = null;
            ensureWatch();
        },
        /** `{typing: false}` shows every line at once (a probe reads them). */
        configure(options = {}) {
            if (options.typing !== undefined) typing = Boolean(options.typing);
        },
        //: Test seams.
        _handle: handle,
        _reattach: reattachRunning,
        _openSetup: openSetup,
    };
})();
