/**
 * gatingAgentBridge.js - Thresholding's answers to the viewer control plane.
 *
 * Core's services/agentBridge.js runs an external agent's commands against
 * this tab and re-dispatches the events it publishes. It never names a
 * plugin: it announces, and whichever plugin owns the subject answers. This
 * file is that answer for gating, in three listeners:
 *
 *   `plexora:agent-state-changed` with `plugin === "gating"` -- the agent
 *     saved gates for this project from another process (a notebook, its own
 *     MCP server). Re-read them the way a page load does, and redraw.
 *   `plexora:agent-command` for `set_active_marker` -- pick the marker the
 *     user is gating, through the same setter the marker dropdown uses.
 *   `plexora:agent-state` -- what `get_state` reports for this tool: the
 *     marker on screen and every gate somebody has actually narrowed.
 *   `plexora:agent-command` for `preview_gate` -- move the slider to a
 *     candidate gate so the user sees what it would call positive, WITHOUT
 *     saving: the stored gate is put back in the list the sidebar autosaves.
 *     With a `show`, the look is played as a person would make it -- the view
 *     and the slider moving in turn -- by gatingAgentShow.js.
 *   `gating.session` events -- an automatic-gating session mirrored into this
 *     tab: a pill over the panel saying so, with Take over. Pause, Resume and
 *     Stop live in core's agent panel (views/agentPanel.js), which hears the
 *     same events -- two places to pause one session was the ambiguity. Only
 *     in the tab the session is mirrored into (`viewer_attached`, and its
 *     `view_id` this tab's bridge session); a dataset run's own word on this
 *     image (`plexora:agent-dataset-progress`, passed on by the agent panel)
 *     says whether the agent is gating it or another one, and Take over is
 *     offered only on an image it is gating.
 *   `plexora:agent-restore` -- the agent's session is over and core is giving
 *     the viewer back: drop the candidate gate on the slider (the stored one
 *     comes back) and return to the marker the user was on.
 *
 * Script scope, and registered once: a plugin's scripts are run once per page
 * however many times the tool is opened and closed, so the controller is looked
 * up at event time (`__plexora.plugins`) rather than captured -- a tool that was
 * removed and reopened has a new one, and a closed tool simply does not answer.
 */
(function () {
    const PLUGIN = "gating";

    function controller() {
        const record = window.__plexora?.plugins?.get(PLUGIN);
        return record?.sidebarController || null;
    }

    window.addEventListener("plexora:agent-state-changed", (event) => {
        const detail = event.detail || {};
        if (detail.plugin !== PLUGIN) return;
        if (detail.kind === "gating.session") {
            const payload = detail.payload || {};
            // A contrast check settled some markers' brightness: the channels
            // nobody set take it (viewerSidebar.syncGatingContrast). Not while
            // an agent holds the view -- the lease's restore does it then.
            if (payload.event === "display" && !window.PlexoraAgentBridge?.hasLease?.()) {
                window.dispatchEvent(new CustomEvent("plexora:display-contrast-changed",
                                                     { detail: { reason: "session" } }));
            }
            if (payload.event === "started") shownAt.clear();
            showPill(payload);
            return;
        }
        const live = controller();
        if (!live?.reloadFromServer) return;
        // This tab's own slider save, echoed back: nothing to take on, and a
        // reload here would land in the middle of a drag. The echo can arrive
        // before the save's own answer, which is what names its revision.
        const own = () => detail.kind === "gating.saved" && live.api?.written?.has(detail.payload?.revision);
        if (own()) return;
        const answered = detail.kind === "gating.saved" ? live.savesAnswered?.() : null;
        // A look still playing goes on showing its gate over the stored one.
        Promise.resolve(answered).then(() => (own() ? null : live.reloadFromServer()
            .then(() => window.PlexoraGatingShow?.repaint?.()))).catch((error) => {
            console.error("gating: could not take on the agent's gates", error);
        });
    });

    window.addEventListener("plexora:agent-command", (event) => {
        const detail = event.detail || {};
        if (detail.type !== "set_active_marker" || detail.claimed) return;
        const live = controller();
        if (!live) return;
        const marker = String(detail.arguments?.marker || "");
        const names = live.getGateMarkerNames();
        if (!names.includes(marker)) {
            // Claimed and rejected rather than left for nobody: this IS the
            // plugin that owns markers, and "no plugin handled it" would send
            // the agent looking for a different one.
            detail.claim(Promise.reject(new Error(
                `${marker || "(no marker)"} is not a marker Thresholding can gate`)), PLUGIN);
            return;
        }
        // Not saved: the agent moving the panel is not the user choosing a
        // marker, and a save here wrote the page's whole list over gates the
        // session had just written (ImageLSP23362, 2026-10-30).
        live.setGateMarker(marker, { persist: false });
        detail.claim({ active_marker: live.gateMarker }, PLUGIN);
    });

    //: marker -> the gate its last look ended on, this session: a later look
    //: at a marker refines from there, not from its stored gate -- with
    //: another marker shown in between, that sent the slider back to the
    //: bottom and played the marker's gating over again from scratch.
    const shownAt = new Map();

    // A candidate gate on the slider, not in the saved list. setGateRange with
    // a BRUSH MOVE repaints the cells and does not save; the list entry it
    // also writes is put straight back, so no later autosave can persist a
    // gate the agent was only showing.
    window.addEventListener("plexora:agent-command", (event) => {
        const detail = event.detail || {};
        if (detail.type !== "preview_gate" || detail.claimed) return;
        const live = controller();
        if (!live) return;
        const args = detail.arguments || {};
        const marker = String(args.marker || "");
        if (!live.getGateMarkerNames().includes(marker)) {
            detail.claim(Promise.reject(new Error(
                `${marker || "(no marker)"} is not a marker Thresholding can gate`)), PLUGIN);
            return;
        }
        // A look still playing would paint over this one.
        window.PlexoraGatingShow?.stop?.();
        if (live.gateMarker !== marker) live.setGateMarker(marker, { persist: false });
        const fullName = live.dataLayer.getFullChannelName(marker);
        const range = live.getGateRange(marker);
        const stored = live.gatingList.gating_channels[fullName];
        const low = Number(args.low);
        const high = args.high === null || args.high === undefined ? (stored || range)[1]
            : Number(args.high);
        if (!Number.isFinite(low) || !Number.isFinite(high) || !(low < high)) {
            detail.claim(Promise.reject(new Error("preview_gate needs low < high")), PLUGIN);
            return;
        }
        const showing = live.agentPreview?.fullName === fullName
            && live.gatingList.selections?.[fullName];
        const from = Number((showing || (shownAt.has(marker) && [shownAt.get(marker)])
            || live.gatingList.selections?.[fullName] || stored || range)[0]);
        const paint = (value, quiet = true) => {
            // The gate to keep is the one stored NOW, read before this frame
            // writes over it -- not the one there when the look began. A gate
            // the session writes while the look plays reaches the page
            // (reloadFromServer, which ends `agentPreview`) and is the one
            // kept; a copy taken at the start went back over it, and the next
            // save wrote that (ImageLSP23362, 2026-10-30: Ki-67, Pan-CK and
            // CD8a written by the session, then saved back to no gate).
            const held = live.agentPreview;
            const now = live.gatingList.gating_channels[fullName];
            const kept = held && held.fullName === fullName ? held.stored
                : (now ? [...now] : null);
            live.setGateRange([value, high], CSVGatingList.events.GATING_BRUSH_MOVE, { quiet });
            if (kept) live.gatingList.gating_channels[fullName] = [...kept];
            else delete live.gatingList.gating_channels[fullName];
            // The cells are drawn from `selections`, which now hold the
            // preview; persistGatingList saves the stored gate in its place
            // until the user (or a reload) replaces it.
            live.agentPreview = { fullName, stored: kept ? [...kept] : null };
        };
        shownAt.set(marker, low);
        // `show`: the look played as a person would make it, from here, while
        // the session goes on (gatingAgentShow.js). Acknowledged at once, with
        // how long its moves take (`ms`), so the session's next look waits
        // for them rather than cutting in half way.
        if (args.show && typeof args.show === "object" && window.PlexoraGatingShow) {
            const played = window.PlexoraGatingShow.play({
                live, marker, paint, from, range, target: [low, high], show: args.show });
            detail.claim({ marker, low, high, saved: false, show: played }, PLUGIN);
            return;
        }
        paint(low, false);
        detail.claim({ marker, low, high, saved: false }, PLUGIN);
    });

    // -- the session pill -----------------------------------------------------

    let pillSession = null;
    let pillPaused = false;
    //: Where the session mirrors, as the last event that said so had it
    //: (`started`, `control`): most events say neither, and keep these.
    let pillViewId = null;
    let pillAttached = false;
    //: A dataset run's word on its images, `{session, progress}` (core's
    //: agent panel passes it on): which one the agent is gating.
    let pillDataset = null;

    //: A dataset run's image states that mean the agent is at it now.
    const GATING_NOW = new Set(["profiling", "gating", "checking"]);

    function pill() {
        return document.getElementById("gating_agent_pill");
    }

    /** Whether the session mirrors into THIS tab: another tab on the same
     *  image hears the same events and is not being shown anything. */
    function mirroredHere() {
        const mine = window.PlexoraAgentBridge?.sessionId?.() || null;
        if (!mine) return false;
        if (pillViewId === null) {
            // Nothing heard yet: a tab reloaded mid-run hears neither
            // `started` nor `control` until something changes. Core's agent
            // panel put its card back from the run's own record, and knows.
            const card = window.PlexoraAgentPanel?.current?.();
            return Boolean(card && card.id === pillSession && card.attached);
        }
        return pillAttached && pillViewId === mine;
    }

    /** This image in a dataset run: `{entry, others}` -- its state and how
     *  many other images are being gated -- or null outside one. */
    function datasetHere() {
        if (!pillDataset || pillDataset.session !== pillSession) return null;
        const progress = pillDataset.progress || {};
        const here = window.flaskVariables?.datasource || "";
        const entry = (progress.images || {})[here];
        if (!entry || typeof entry !== "object") return null;
        const counted = Number(progress.counts?.images_active);
        const others = Number.isFinite(counted)
            ? counted - (GATING_NOW.has(entry.state) ? 1 : 0)
            : Object.entries(progress.images || {})
                .filter(([name, image]) => name !== here && GATING_NOW.has(image?.state)).length;
        return { entry, others: Math.max(0, others) };
    }

    function showPill(payload) {
        const element = pill();
        const live = controller();
        if (!element || !live || !payload.session_id) return;
        if (payload.event === "finished") {
            element.hidden = true;
            pillSession = null;
            pillPaused = false;
            pillViewId = null;
            pillAttached = false;
            return;
        }
        if (payload.session_id !== pillSession) {
            pillPaused = false;
            pillViewId = null;
            pillAttached = false;
        }
        pillSession = payload.session_id;
        // `control` carries the pause state; `started` is a fresh run.
        if (payload.paused !== undefined) pillPaused = Boolean(payload.paused);
        else if (payload.event === "started") pillPaused = false;
        if (payload.view_id) pillViewId = String(payload.view_id);
        if (payload.viewer_attached !== undefined) pillAttached = Boolean(payload.viewer_attached);
        // Taken over from the agent panel (core): the marker it was on is
        // locked now, and the provenance readout says so.
        if (payload.taken_over) live.loadProvenance?.();
        paintPill();
    }

    function paintPill() {
        const element = pill();
        if (!element || !controller() || !pillSession) return;
        if (!mirroredHere()) {
            element.hidden = true;
            return;
        }
        // In a dataset run the agent may be at another image: say so, and
        // offer no Take over of a marker it is not gating here.
        const dataset = datasetHere();
        const gatingHere = !dataset || GATING_NOW.has(dataset.entry.state);
        let words = "An agent is gating this image";
        if (pillPaused) {
            words = "Agent gating paused";
        } else if (!gatingHere) {
            const n = dataset.others;
            const elsewhere = n ? `Agent gating ${n} other ${n === 1 ? "image" : "images"}`
                : "Agent gating this dataset";
            const state = dataset.entry.state;
            words = `${elsewhere} · this one ${state === "review" ? "needs review"
                : state === "done" ? "is done" : "is queued"}`;
        }
        element.replaceChildren();
        const text = document.createElement("span");
        text.className = "gating-agent-pill-text";
        text.textContent = words;
        text.title = text.textContent;
        element.appendChild(text);
        if (gatingHere) {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "gating-agent-pill-action";
            button.dataset.action = "take_over";
            button.textContent = "Take over";
            button.title = "Pause the agent and lock the marker on screen, so its gate is yours";
            button.addEventListener("click", () => controlSession("take_over"));
            element.appendChild(button);
        }
        element.hidden = false;
    }

    // A dataset run's images moved on (core's agent panel, the one place
    // that reads them off the session's events).
    window.addEventListener("plexora:agent-dataset-progress", (event) => {
        const detail = event.detail || {};
        if (!detail.session_id) return;
        pillDataset = detail.done || !detail.dataset_progress ? null
            : { session: detail.session_id, progress: detail.dataset_progress };
        if (detail.session_id === pillSession) paintPill();
    });

    async function controlSession(action) {
        const live = controller();
        if (!live || !pillSession) return;
        try {
            await live.api.controlAgentSession(pillSession, action,
                                               action === "take_over" ? live.gateMarker : null);
            showPill({ session_id: pillSession, event: "control", paused: true });
            if (action === "take_over") {
                // The view is the user's again: their channels and windows
                // back, not the agent's inspection windows left on screen.
                await window.PlexoraAgentBridge?.restore?.({ reason: "taken_over" });
                await live.loadProvenance();
            }
        } catch (error) {
            window.PlexoraToast?.show?.({ title: "The agent's session did not answer",
                                         note: String(error.message || error), lines: [] });
        }
    }

    // The viewer given back. A candidate still on the slider goes (forcing
    // the same marker reselects its STORED gate and clears `agentPreview`),
    // then the marker the user was on before the agent moved it -- neither
    // mirrored into a channel slot: core restores the channels itself.
    window.addEventListener("plexora:agent-restore", (event) => {
        const detail = event.detail || {};
        window.PlexoraGatingShow?.stop?.();
        shownAt.clear();
        const live = controller();
        if (!live) return;
        const work = Promise.resolve().then(() => {
            if (live.agentPreview && live.gateMarker) {
                live.setGateMarker(live.gateMarker, { force: true, syncSlot: false });
            }
            // Detached ("Continue in background"): the user keeps the marker
            // on screen; only the agent's candidate gate is dropped.
            const leased = detail.reason !== "detached"
                && detail.plugins && detail.plugins[PLUGIN] && detail.plugins[PLUGIN].active_marker;
            if (leased && leased !== live.gateMarker && live.getGateMarkerNames().includes(leased)) {
                live.setGateMarker(leased, { syncSlot: false });
            }
            return { active_marker: live.gateMarker || null };
        });
        if (typeof detail.wait === "function") detail.wait(work);
    });

    window.addEventListener("plexora:agent-state", (event) => {
        const live = controller();
        if (!live || !event.detail?.contribute) return;
        event.detail.contribute(PLUGIN, {
            active_marker: live.gateMarker || null,
            gates: live.getCustomGatedChannels(),
        });
    });

    // The Analyze notebook's Gate cells step, "View in viewer": it leaves
    // `{project, marker, at}` here and opens this project with the gating
    // panel. The panel comes up on that marker once its saved list is on
    // screen; a note for another project, or older than two minutes, is
    // left alone (and an old one dropped).
    const HANDOFF_KEY = "plexora:gating-handoff";

    function takeHandoff() {
        let note = null;
        try {
            note = JSON.parse(window.sessionStorage.getItem(HANDOFF_KEY) || "null");
        } catch (err) { return; }
        if (!note || !note.marker) return;
        if (Date.now() - Number(note.at || 0) > 120000) {
            try { window.sessionStorage.removeItem(HANDOFF_KEY); } catch (err) { /* ignore */ }
            return;
        }
        const here = window.flaskVariables?.datasource || document.body?.dataset?.plexoraDatasource || "";
        if (note.project && here && note.project !== here) return;
        // The marker is taken once; the notebook's left-out markers stay for
        // the gating list (PlexoraGatingScope), which is built later, once the
        // dataset description arrives.
        try {
            const left = Array.isArray(note.markers_left_out) ? note.markers_left_out : [];
            if (left.length) {
                window.sessionStorage.setItem(HANDOFF_KEY, JSON.stringify({
                    project: note.project, at: note.at, markers_left_out: left,
                }));
            } else {
                window.sessionStorage.removeItem(HANDOFF_KEY);
            }
        } catch (err) { /* ignore */ }
        const marker = String(note.marker);
        const deadline = Date.now() + 30000;
        // The panel restores its own saved marker once its list arrives, which
        // can land after the first try: the marker is set again until it has
        // stayed for two checks in a row.
        let held = 0;
        (function attempt() {
            const live = controller();
            const ready = live && !live.sidebar?.isRestoring?.() && live.getGateMarkerNames?.().length;
            if (ready && !live.getGateMarkerNames().includes(marker)) return;
            if (ready && live.gateMarker === marker) {
                held += 1;
                if (held >= 2) return;
            } else if (ready) {
                held = 0;
                live.setGateMarker(marker, { persist: false });
            }
            if (Date.now() < deadline) setTimeout(attempt, ready ? 1000 : 250);
        })();
    }

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", takeHandoff);
    else takeHandoff();
    // The router keeps the viewer alive behind other pages: a later handoff
    // arrives with the viewer coming back, not with a page load.
    window.addEventListener("plexora:viewer-shown", takeHandoff);
})();
