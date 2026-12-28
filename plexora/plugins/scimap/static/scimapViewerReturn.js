// On every viewer page: the SCIMAP step being looked at, and the way back.
//
// A step's TV button records an overlay on the server (server/overlay.py) and
// opens the viewer. This script, loaded with every viewer page, asks for that
// overlay; when it is about the project on screen it colours the cells by it
// (Cell Explorer's colour-by, the annotation `scimap`) and floats a card with
// the way back to the notebook.
//
// Walking a dataset image by image is a full page load each time, so this
// runs again on the next image and the overlay follows -- until the user
// dismisses it here or views another step. It is its own card, not a
// PlexoraToast: a dataset walk shows a toast of its own, which would replace
// ours.
(function () {
    "use strict";
    if (typeof window === "undefined" || window.__scimapReturn) return;
    // The view inside a notebook step (scimapLive.js): the notebook is around it, there is no way back to show.
    if (window.parent !== window && new URLSearchParams(window.location.search).has("watch")) return;
    window.__scimapReturn = true;

    const RETURN_KEY = "plexora:scimap-return";
    // Left by the notebook's "Draw in the viewer" (scimapRegions.js).
    const DRAW_KEY = "plexora:scimap-draw";
    // Left by the notebook on its way to gate here (scimapWorkspace.noteGating): Done goes back.
    const GATING_KEY = "plexora:scimap-gating";
    // Left by the notebook on its way to watch the assistant gate (scimapLive.js).
    const LIVE_KEY = "plexora:scimap-live";
    // Read by the notebook on the way back (scimapWorkspace.afterRegate): the Cell types step to recompute.
    const REGATE_KEY = "plexora:scimap-regate";
    const ANNOTATION = "scimap";

    function url(path) {
        return typeof window.plexoraUrl === "function" ? window.plexoraUrl(path) : path;
    }

    function project() {
        return (window.flaskVariables && window.flaskVariables.datasource) ||
            (document.body && document.body.dataset && document.body.dataset.plexoraDatasource) || "";
    }

    // Gating opened from a notebook offers the markers the notebook analyses: those left out at Prepare
    // (`markers_left_out`, carried by noteGating and the Gate step's handoff) are not rows in its list
    // (csvGatingList.js asks here). Read when the list is built, so it holds whenever this script loads.
    const GATE_HANDOFF_KEY = "plexora:gating-handoff";
    const NOTE_AGE = 6 * 60 * 60 * 1000;
    // Notebooks a note here names that have since been deleted: their notes are dropped, so a project
    // imported again under the same name is not greeted with a deleted notebook's card or its scope.
    const gone = new Set();

    /** Whether the notebook a note names still exists. Unknown (no answer) counts as yes: a server that
     *  does not answer is no reason to lose the way back. */
    async function stillThere(id) {
        if (!id) return true;
        if (gone.has(id)) return false;
        try {
            const response = await fetch(url("/plugins/scimap/api/notebooks/" + encodeURIComponent(id) + "/exists"));
            if (!response.ok) return true;
            const answer = await response.json();
            if (answer && answer.exists === false) {
                gone.add(id);
                return false;
            }
        } catch (err) { /* unknown: kept */ }
        return true;
    }

    /** Drops the notes of deleted notebooks; run as the page loads, before a tool builds anything. */
    async function pruneNotes() {
        for (const key of [GATING_KEY, DRAW_KEY, LIVE_KEY]) {
            let note = null;
            try { note = JSON.parse(window.sessionStorage.getItem(key) || "null"); } catch (err) { note = null; }
            if (note && note.notebook_id && !(await stillThere(note.notebook_id))) {
                try { window.sessionStorage.removeItem(key); } catch (err) { /* it expires */ }
            }
        }
    }
    const pruned = pruneNotes();

    window.PlexoraGatingScope = window.PlexoraGatingScope || {};
    window.PlexoraGatingScope.hidden = function () {
        const here = project();
        for (const key of [GATING_KEY, GATE_HANDOFF_KEY]) {
            let note = null;
            try { note = JSON.parse(window.sessionStorage.getItem(key) || "null"); } catch (err) { note = null; }
            if (!note || Date.now() - (note.at || 0) > NOTE_AGE) continue;
            if (note.notebook_id && gone.has(note.notebook_id)) continue;
            const on = key === GATING_KEY ? (note.projects || []).indexOf(here) >= 0 : note.project === here;
            const left = (note.markers_left_out || []).map(String);
            if (on && left.length) return { markers: left, by: note.title || "the notebook" };
        }
        return null;
    };

    function whenReady(timeout) {
        const deadline = Date.now() + (timeout || 30000);
        return new Promise((resolve) => {
            (function check() {
                if (window.__plexoraReady && window.PlexoraAgentBridge) return resolve(true);
                if (Date.now() > deadline) return resolve(false);
                setTimeout(check, 150);
            })();
        });
    }

    /** A viewer opened with `?tool=cell_explorer` shows the panel the server drew, registered a moment after the
     *  page is ready: a colour asked for before that would open Cell Explorer a second time (two panels, each
     *  painting the other's legend). Wait for it, briefly. */
    async function toolSettled() {
        const wanted = new URLSearchParams(window.location.search).get("tool") === "cell_explorer";
        const tools = window.PlexoraToolLoader;
        if (!wanted || !tools || typeof tools.isToolOpen !== "function") return;
        for (let i = 0; i < 60 && !tools.isToolOpen("cell_explorer"); i += 1) await new Promise((r) => setTimeout(r, 250));
    }

    async function colour(attempts) {
        await toolSettled();
        for (let i = 0; i < attempts; i += 1) {
            try {
                await window.PlexoraAgentBridge.run("set_color_by", { column: ANNOTATION });
                return true;
            } catch (err) {
                await new Promise((r) => setTimeout(r, 500));
            }
        }
        return false;
    }

    function backHref(overlay) {
        try {
            const note = JSON.parse(window.sessionStorage.getItem(RETURN_KEY) || "null");
            if (note && note.notebook_id === overlay.notebook_id && note.href) return note.href;
        } catch (err) { /* fall through */ }
        return url("/plugins/scimap/notebook/" + encodeURIComponent(overlay.notebook_id));
    }

    const ICON = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2.5" y="7" width="19" height="13" rx="2"/>' +
        '<path d="m8 3 4 4 4-4"/></svg>';
    const BACK = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 12H5M11 6l-6 6 6 6"/></svg>';
    const CLOSE = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>';

    // The viewer's own liquid glass (viewer.css `.plx-view-back`, the
    // bookmark tray): the tissue blurred through a dark pill.
    const STYLE = `
#sm_viewer_return{position:fixed;left:50%;bottom:28px;transform:translateX(-50%);z-index:950;display:flex;width:max-content;
 touch-action:none;
 align-items:center;gap:10px;height:40px;padding:0 5px 0 14px;box-sizing:border-box;max-width:calc(100vw - 32px);
 border-radius:999px;color:var(--text-primary,#eef1f6);font:13px 'Source Sans Pro','Source Sans 3',system-ui,sans-serif;
 -webkit-backdrop-filter:blur(18px) saturate(170%) brightness(1.05);backdrop-filter:blur(18px) saturate(170%) brightness(1.05);
 background:linear-gradient(180deg,rgba(34,40,52,.66),rgba(12,16,22,.62) 70%);border:1px solid rgba(255,255,255,.16);
 box-shadow:inset 0 1px 0 rgba(255,255,255,.16),inset 0 -1px 0 rgba(255,255,255,.03),0 8px 24px rgba(0,0,0,.32);
 animation:sm-return-in var(--duration-fast,140ms) var(--ease-standard,cubic-bezier(.2,0,0,1))}
#sm_viewer_return.is-placed{transform:none;animation:sm-return-fade var(--duration-fast,140ms) ease-out}
#sm_viewer_return.is-placed.is-leaving{animation:sm-return-fade 120ms ease-in reverse forwards}
@keyframes sm-return-fade{from{opacity:0}to{opacity:1}}
#sm_viewer_return.is-dragging{cursor:grabbing;user-select:none;transition:none}
#sm_viewer_return .sm-r-grip{width:14px;height:24px;margin-left:-8px;flex:none;cursor:grab;border-radius:6px;opacity:.55;
 background-image:radial-gradient(currentColor 1.2px,transparent 1.3px);background-size:6px 6px;background-position:1px 3px}
#sm_viewer_return .sm-r-grip:hover{opacity:.9;background-color:rgba(255,255,255,.06)}
#sm_viewer_return.is-dragging .sm-r-grip{cursor:grabbing}
#sm_viewer_return.is-leaving{animation:sm-return-out 120ms var(--ease-standard,cubic-bezier(.2,0,0,1)) forwards}
#sm_viewer_return .sm-r-text{display:flex;align-items:center;gap:8px;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#sm_viewer_return .sm-r-text svg{flex:none;color:var(--text-secondary,#aab3c2)}
#sm_viewer_return .sm-r-title{font-weight:600}
#sm_viewer_return .sm-r-rest{color:var(--text-secondary,#aab3c2);overflow:hidden;text-overflow:ellipsis}
#sm_viewer_return button{font:inherit;cursor:pointer;flex:none;display:inline-flex;align-items:center;justify-content:center;
 color:inherit;transition:background 120ms,border-color 120ms,transform 120ms}
#sm_viewer_return .sm-r-back{height:30px;gap:6px;padding:0 12px;border-radius:999px;font-size:12px;font-weight:600;
 background:rgba(255,255,255,.12);border:1px solid rgba(255,255,255,.2)}
#sm_viewer_return .sm-r-back:hover{background:rgba(255,255,255,.18);border-color:rgba(255,255,255,.3)}
#sm_viewer_return .sm-r-back:active{transform:scale(.98)}
#sm_viewer_return .sm-r-back.is-quiet{background:transparent;border-color:transparent;color:var(--text-secondary,#aab3c2)}
#sm_viewer_return .sm-r-back.is-quiet:hover{background:rgba(255,255,255,.1);color:var(--text-primary,#eef1f6)}
#sm_viewer_return .sm-r-close{width:30px;height:30px;border-radius:999px;border:0;background:transparent;color:var(--text-secondary,#aab3c2)}
#sm_viewer_return .sm-r-close:hover{background:rgba(255,255,255,.1);color:var(--text-primary,#eef1f6)}
#sm_viewer_return button:focus-visible{outline:2px solid var(--accent-channel,#38bdf8);outline-offset:2px}
#sm_viewer_return .sm-r-pair{display:flex;align-items:center;gap:4px;flex:none}
#sm_viewer_return .sm-r-side{height:30px;gap:7px;padding:0 9px 0 10px;border-radius:999px;font-size:12.5px;font-weight:600;
 background:rgba(255,255,255,.08);border:1px solid rgba(255,255,255,.14);max-width:190px}
#sm_viewer_return .sm-r-side:hover,#sm_viewer_return .sm-r-side[aria-expanded="true"]{background:rgba(255,255,255,.16);border-color:rgba(255,255,255,.26)}
#sm_viewer_return .sm-r-side span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#sm_viewer_return .sm-r-dot,#sm_viewer_pick .sm-r-dot{width:10px;height:10px;border-radius:3px;flex:none;background:conic-gradient(#3d7bff 0 25%,#22e07a 0 50%,#ffd23d 0 75%,#ff4d4d 0)}
#sm_viewer_return .sm-r-arrow{color:var(--text-secondary,#aab3c2);padding:0 2px}
#sm_viewer_return .sm-r-sep{width:1px;height:20px;background:rgba(255,255,255,.16);flex:none}
#sm_viewer_return .sm-r-switch{gap:7px;height:30px;padding:0 8px;border-radius:999px;border:0;background:transparent;font-size:12.5px;color:var(--text-secondary,#c4cbd6)}
#sm_viewer_return .sm-r-switch:hover{background:rgba(255,255,255,.08);color:var(--text-primary,#eef1f6)}
#sm_viewer_return .sm-r-knob{width:26px;height:15px;border-radius:999px;background:rgba(255,255,255,.22);position:relative;flex:none;transition:background 140ms}
#sm_viewer_return .sm-r-knob::after{content:"";position:absolute;left:2px;top:2px;width:11px;height:11px;border-radius:50%;background:#fff;transition:transform 160ms}
#sm_viewer_return .sm-r-switch[aria-checked="true"]{color:var(--text-primary,#eef1f6)}
#sm_viewer_return .sm-r-switch[aria-checked="true"] .sm-r-knob{background:var(--accent-channel,#38bdf8)}
#sm_viewer_return .sm-r-switch[aria-checked="true"] .sm-r-knob::after{transform:translateX(11px)}
#sm_viewer_return .sm-r-seg{display:inline-flex;height:28px;padding:2px;border-radius:999px;background:rgba(255,255,255,.08);flex:none}
#sm_viewer_return .sm-r-seg button{height:24px;padding:0 10px;border-radius:999px;border:0;background:transparent;font-size:12px;color:var(--text-secondary,#c4cbd6)}
#sm_viewer_return .sm-r-seg button[aria-pressed="true"]{background:rgba(255,255,255,.2);color:var(--text-primary,#eef1f6);font-weight:600}
#sm_viewer_return.is-busy .sm-r-pair{opacity:.6;pointer-events:none}
#sm_viewer_return .sm-r-tune{width:30px;height:30px;border-radius:999px;border:0;background:transparent;color:var(--text-secondary,#c4cbd6)}
#sm_viewer_return .sm-r-tune:hover,#sm_viewer_return .sm-r-tune[aria-expanded="true"]{background:rgba(255,255,255,.12);color:var(--text-primary,#eef1f6)}
#sm_viewer_pick.sm-r-tunepop{min-width:230px;padding:6px 10px 10px}
#sm_viewer_pick .sm-r-tunerow{display:grid;grid-template-columns:84px 1fr;align-items:center;gap:6px;min-height:24px;font-size:12px}
#sm_viewer_pick .sm-r-tunerow input[type=range]{width:100%}
#sm_viewer_pick .sm-r-tunehint{margin:6px 0 0;font-size:11.5px;line-height:1.35;color:var(--text-secondary,#aab3c2);max-width:260px}
#sm_viewer_pick{position:fixed;z-index:960;min-width:200px;max-height:min(420px,60vh);overflow:auto;padding:5px;box-sizing:border-box;
 border-radius:12px;color:var(--text-primary,#eef1f6);font:13px 'Source Sans Pro','Source Sans 3',system-ui,sans-serif;
 -webkit-backdrop-filter:blur(18px) saturate(170%);backdrop-filter:blur(18px) saturate(170%);
 background:linear-gradient(180deg,rgba(34,40,52,.86),rgba(12,16,22,.84));border:1px solid rgba(255,255,255,.16);box-shadow:0 12px 32px rgba(0,0,0,.4)}
#sm_viewer_pick .sm-r-pick-title{padding:6px 9px 5px;font-size:11px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--text-secondary,#aab3c2)}
#sm_viewer_pick button{display:flex;align-items:center;gap:9px;width:100%;height:30px;padding:0 9px;border:0;border-radius:8px;background:transparent;
 color:inherit;font:inherit;cursor:pointer;text-align:left}
#sm_viewer_pick button:hover,#sm_viewer_pick button:focus-visible{background:rgba(255,255,255,.1);outline:none}
#sm_viewer_pick button[aria-checked="true"]{font-weight:600;background:rgba(255,255,255,.14)}
@keyframes sm-return-in{from{opacity:0;transform:translate(-50%,6px)}to{opacity:1;transform:translate(-50%,0)}}
@keyframes sm-return-out{to{opacity:0;transform:translate(-50%,6px)}}
@media (prefers-reduced-motion:reduce){#sm_viewer_return,#sm_viewer_return.is-placed{transform:none;animation:sm-return-fade var(--duration-fast,140ms) ease-out}
#sm_viewer_return.is-placed.is-leaving{animation:sm-return-fade 120ms ease-in reverse forwards}
@keyframes sm-return-fade{from{opacity:0}to{opacity:1}}
#sm_viewer_return.is-dragging{cursor:grabbing;user-select:none;transition:none}
#sm_viewer_return .sm-r-grip{width:14px;height:24px;margin-left:-8px;flex:none;cursor:grab;border-radius:6px;opacity:.55;
 background-image:radial-gradient(currentColor 1.2px,transparent 1.3px);background-size:6px 6px;background-position:1px 3px}
#sm_viewer_return .sm-r-grip:hover{opacity:.9;background-color:rgba(255,255,255,.06)}
#sm_viewer_return.is-dragging .sm-r-grip{cursor:grabbing}
#sm_viewer_return.is-leaving{animation:none}}`;

    function style() {
        if (document.getElementById("sm_viewer_return_style")) return;
        const node = document.createElement("style");
        node.id = "sm_viewer_return_style";
        node.textContent = STYLE;
        document.head.appendChild(node);
    }

    function remove(animate) {
        const node = document.getElementById("sm_viewer_return");
        if (!node) return;
        if (!animate) { node.remove(); return; }
        node.classList.add("is-leaving");
        setTimeout(() => node.remove(), 130);
    }

    function card(overlay, coloured) {
        remove(false);
        style();
        const node = document.createElement("div");
        node.id = "sm_viewer_return";
        node.dataset.kind = overlay.kind || "";
        node.setAttribute("role", "status");
        const text = document.createElement("span");
        text.className = "sm-r-text";
        text.innerHTML = ICON;
        const strong = document.createElement("span");
        strong.className = "sm-r-title";
        strong.textContent = overlay.title || "SCIMAP";
        const rest = document.createElement("span");
        rest.className = "sm-r-rest";
        const where = overlay.context && overlay.context.kind === "dataset"
            ? " · on every image of " + overlay.context.name : "";
        rest.textContent = overlay.rest !== undefined ? overlay.rest
            : (coloured ? "" : " · open Cell Explorer and color by SCIMAP") + where;
        text.append(strong, rest);

        const gating = overlay.kind === "gating";
        const back = document.createElement("button");
        back.type = "button";
        back.className = "sm-r-back";
        back.innerHTML = gating ? "<span>Done</span>" : BACK + "<span>Back to analysis</span>";
        if (gating) back.title = overlay.cell ? "Back to the notebook, to recompute the cell types with these gates"
            : "Back to the notebook" + (overlay.stage ? ", gating done" : "");
        back.addEventListener("click", async () => {
            if (gating) {
                back.disabled = true;
                await gatingDone(overlay);
            }
            const href = backHref(overlay);
            // Gone at once: the viewer stays alive behind the notebook page,
            // and this card is the viewer's, not the notebook's.
            remove(false);
            if (window.PlexoraRouter && typeof window.PlexoraRouter.go === "function") window.PlexoraRouter.go(href);
            else window.location.href = href;
        });

        const close = document.createElement("button");
        close.type = "button";
        close.className = "sm-r-close";
        // Drawing and gating only hide: the trip goes on (the next image shows the card again).
        const drawing = overlay.kind === "draw" || overlay.kind === "live" || gating;
        close.setAttribute("aria-label", drawing ? "Hide" : "Stop showing the SCIMAP result");
        close.title = drawing ? "Hide" : "Stop showing the SCIMAP result";
        close.innerHTML = CLOSE;
        close.addEventListener("click", async () => {
            remove(true);
            if (drawing) return;
            if ((overlay.kind === "pair" || overlay.kind === "polar") && window.PlexoraAgentBridge) dimImage(1);
            try {
                await fetch(url("/plugins/scimap/api/overlay"), { method: "DELETE" });
            } catch (err) { /* it will be offered again next load */ }
        });
        node.append(text);
        const bar = overlay.kind === "pair" && overlay.pair ? pairBar(overlay, node)
            : overlay.kind === "polar" && overlay.polar ? polarBar(overlay, node) : null;
        // A pair steps the image back as the notebook's map does (scimapEmbed.js PAIR_IMAGE, PAIR_IMAGE_DISTANCE), so
        // the cells' colours read: the viewer's image layer, for this page view only (a layer's opacity is never
        // saved), until the pair is closed.
        if (bar && window.PlexoraAgentBridge) dimImage(overlay.pair && overlay.pair.tool === "distance" && overlay.pair.to ? 0.38 : 0.55);
        else if (dimmed && window.PlexoraAgentBridge) dimImage(1);
        if (bar) {
            // The pair names itself on the bar: the title keeps only the step's name.
            strong.textContent = String(overlay.title || "SCIMAP").split(":")[0];
            rest.textContent = "";
            node.append(bar);
        }
        // Gating has both ways back (owner, 2026-12-22): Done says the gating is finished; Back to analysis
        // only goes back, the gating left as it is, as every other trip to the viewer goes back.
        let leave = null;
        if (gating) {
            leave = document.createElement("button");
            leave.type = "button";
            leave.className = "sm-r-back is-quiet";
            leave.innerHTML = BACK + "<span>Back to analysis</span>";
            leave.title = "Back to the notebook; gating stays open";
            leave.addEventListener("click", async () => {
                leave.disabled = true;
                await undoRoute(overlay);
                const href = backHref(overlay);
                remove(false);
                if (window.PlexoraRouter && typeof window.PlexoraRouter.go === "function") window.PlexoraRouter.go(href);
                else window.location.href = href;
            });
        }
        node.append(...[leave, back, close].filter(Boolean));
        node.prepend(grip(node));
        document.body.appendChild(node);
        place(node);
    }

    // -- where the card sits: centred under the image, or where the person dragged it ---------------------------

    const PLACE_KEY = "plexora:scimap-return-place";

    /** The image's own area (the viewer, without the sidebars). */
    function stage() {
        const el = document.getElementById("openseadragon_wrapper") || document.getElementById("openseadragon");
        const r = el && el.getBoundingClientRect();
        return r && r.width > 0 ? r : { left: 0, top: 0, width: window.innerWidth, height: window.innerHeight };
    }

    function savedPlace() {
        try {
            const v = JSON.parse(window.localStorage.getItem(PLACE_KEY) || "null");
            return v && Number.isFinite(v.x) && Number.isFinite(v.y) ? v : null;
        } catch (err) { return null; }
    }

    /** Centred under the image by default; dragged, it keeps its place as a share of the image's area, so a
     *  wider sidebar or window moves it with the image. Always fully on screen. */
    function place(node) {
        if (!node || !node.isConnected) return;
        const box = stage();
        const w = node.offsetWidth, hgt = node.offsetHeight;
        const at = savedPlace();
        let left, top;
        if (at) {
            left = box.left + at.x * box.width - w / 2;
            top = box.top + at.y * box.height - hgt / 2;
        } else {
            left = box.left + (box.width - w) / 2;
            top = box.top + box.height - hgt - 28;
        }
        left = Math.max(8, Math.min(window.innerWidth - w - 8, left));
        top = Math.max(8, Math.min(window.innerHeight - hgt - 8, top));
        node.classList.add("is-placed");
        node.style.left = left + "px";
        node.style.top = top + "px";
        node.style.bottom = "auto";
    }

    function grip(node) {
        const handle = document.createElement("span");
        handle.className = "sm-r-grip";
        handle.setAttribute("role", "button");
        handle.setAttribute("tabindex", "0");
        handle.setAttribute("aria-label", "Move. Double-click to centre again");
        handle.title = "Drag to move · double-click to centre";
        handle.addEventListener("pointerdown", (e) => {
            if (e.button !== 0) return;
            e.preventDefault();
            const r = node.getBoundingClientRect();
            const dx = e.clientX - r.left, dy = e.clientY - r.top;
            node.classList.add("is-dragging");
            handle.setPointerCapture(e.pointerId);
            const move = (ev) => {
                const left = Math.max(8, Math.min(window.innerWidth - r.width - 8, ev.clientX - dx));
                const top = Math.max(8, Math.min(window.innerHeight - r.height - 8, ev.clientY - dy));
                node.style.left = left + "px";
                node.style.top = top + "px";
            };
            const up = () => {
                handle.removeEventListener("pointermove", move);
                handle.removeEventListener("pointerup", up);
                handle.removeEventListener("pointercancel", up);
                node.classList.remove("is-dragging");
                const box = stage(), now = node.getBoundingClientRect();
                const at = { x: (now.left + now.width / 2 - box.left) / box.width, y: (now.top + now.height / 2 - box.top) / box.height };
                try { window.localStorage.setItem(PLACE_KEY, JSON.stringify(at)); } catch (err) { /* this page view only */ }
            };
            handle.addEventListener("pointermove", move);
            handle.addEventListener("pointerup", up);
            handle.addEventListener("pointercancel", up);
        });
        const centre = () => {
            try { window.localStorage.removeItem(PLACE_KEY); } catch (err) { /* nothing kept */ }
            place(node);
        };
        handle.addEventListener("dblclick", centre);
        handle.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); centre(); } });
        return handle;
    }

    // The image's area changes with the window and the sidebars: the card follows it.
    let placing = 0;
    const replace = () => {
        cancelAnimationFrame(placing);
        placing = requestAnimationFrame(() => place(document.getElementById("sm_viewer_return")));
    };
    window.addEventListener("resize", replace);
    if (typeof ResizeObserver === "function") {
        let tries = 0;
        const watch = () => {
            const el = document.getElementById("openseadragon_wrapper");
            if (el) new ResizeObserver(replace).observe(el);
            else if ((tries += 1) < 30) setTimeout(watch, 1000);
        };
        watch();
    }

    // -- a pair of cell types: the notebook's controls, on the viewer ---------------------------------------------
    //
    // "See in tissue" then the share button: the viewer shows the pair as the notebook's map did. Its From and To,
    // its lines and density (and a distance's Linear | Log) change here as they do on the notebook's bar; the
    // server keeps the change in the overlay and Cell Explorer colours again (`/api/overlay/pair`).

    function closePick() {
        const pop = document.getElementById("sm_viewer_pick");
        if (!pop) return;
        if (pop.__anchor) pop.__anchor.setAttribute("aria-expanded", "false");
        pop.remove();
        document.removeEventListener("pointerdown", pop.__away, true);
        document.removeEventListener("keydown", pop.__key, true);
    }

    function pick(anchor, title, items, value, onPick) {
        const open = document.getElementById("sm_viewer_pick");
        const same = open && open.__anchor === anchor;
        closePick();
        if (same) return;
        const pop = document.createElement("div");
        pop.id = "sm_viewer_pick";
        pop.setAttribute("role", "menu");
        pop.setAttribute("aria-label", title);
        const head = document.createElement("div");
        head.className = "sm-r-pick-title";
        head.textContent = title;
        pop.append(head);
        items.forEach((item) => {
            const b = document.createElement("button");
            b.type = "button";
            b.setAttribute("role", "menuitemradio");
            b.setAttribute("aria-checked", String(item.value === value));
            const dot = document.createElement("span");
            dot.className = "sm-r-dot";
            if (item.color) dot.style.background = item.color;
            const name = document.createElement("span");
            name.textContent = item.label;
            b.append(dot, name);
            b.addEventListener("click", () => { closePick(); if (item.value !== value) onPick(item.value); });
            pop.append(b);
        });
        document.body.append(pop);
        const r = anchor.getBoundingClientRect();
        const w = Math.max(pop.offsetWidth, r.width);
        pop.style.left = Math.max(8, Math.min(window.innerWidth - w - 8, r.left)) + "px";
        pop.style.bottom = (window.innerHeight - r.top + 8) + "px";
        pop.__anchor = anchor;
        anchor.setAttribute("aria-expanded", "true");
        pop.__away = (e) => { if (!pop.contains(e.target) && e.target !== anchor && !anchor.contains(e.target)) closePick(); };
        pop.__key = (e) => { if (e.key === "Escape") { e.stopPropagation(); closePick(); anchor.focus(); } };
        document.addEventListener("pointerdown", pop.__away, true);
        document.addEventListener("keydown", pop.__key, true);
        const chosen = pop.querySelector('[aria-checked="true"]') || pop.querySelector("button");
        if (chosen) chosen.focus({ preventScroll: false });
    }

    function pairBar(overlay, node) {
        const p = overlay.pair;
        const distance = p.tool === "distance";
        const colors = p.colors || {};
        const choices = (p.choices || []).slice();
        [p.from, p.to].forEach((v) => { if (v && choices.indexOf(v) < 0) choices.push(v); });
        const every = (side) => (distance ? (side === "from" ? "Every cell" : "Nearest type") : "Every cell type");
        const bar = document.createElement("span");
        bar.className = "sm-r-pair";

        async function change(patch) {
            closePick();
            node.classList.add("is-busy");
            try {
                const response = await fetch(url("/plugins/scimap/api/overlay/pair"), { method: "POST",
                    headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch) });
                const answer = await response.json();
                if (!response.ok || !answer.overlay) throw new Error(answer.message || "The pair could not be changed.");
                card(answer.overlay, true);
                // Cell Explorer hears the change from the server; asked again here in case this page missed it.
                if (window.PlexoraAgentBridge) colour(3);
            } catch (err) {
                node.classList.remove("is-busy");
                if (window.PlexoraToast && window.PlexoraToast.show) window.PlexoraToast.show({ title: err.message || String(err), tone: "warning" });
            }
        }

        const side = (key) => {
            const value = p[key] || null;
            const b = document.createElement("button");
            b.type = "button";
            b.className = "sm-r-side";
            b.setAttribute("aria-haspopup", "menu");
            b.setAttribute("aria-expanded", "false");
            b.setAttribute("aria-label", (key === "from" ? "From: " : "To: ") + (value || every(key)) + ". Change");
            b.title = key === "from" ? "Change From" : "Change To";
            const dot = document.createElement("span");
            dot.className = "sm-r-dot";
            if (value && colors[value]) dot.style.background = colors[value];
            const name = document.createElement("span");
            name.textContent = value || every(key);
            b.append(dot, name);
            b.insertAdjacentHTML("beforeend", '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
                'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>');
            b.addEventListener("click", () => {
                const items = [{ value: null, label: every(key) }].concat(choices.map((c) => ({ value: c, label: c, color: colors[c] })));
                pick(b, key === "from" ? "From" : "To", items, value, (v) => change({ [key]: v }));
            });
            return b;
        };
        const toggle = (key, label, on, tip) => {
            const b = document.createElement("button");
            b.type = "button";
            b.className = "sm-r-switch";
            b.setAttribute("role", "switch");
            b.setAttribute("aria-checked", String(Boolean(on)));
            b.title = tip;
            const knob = document.createElement("span");
            knob.className = "sm-r-knob";
            const name = document.createElement("span");
            name.textContent = label;
            b.append(knob, name);
            b.addEventListener("click", () => change({ [key]: !on }));
            return b;
        };
        const arrow = document.createElement("span");
        arrow.className = "sm-r-arrow";
        arrow.setAttribute("aria-hidden", "true");
        arrow.textContent = "\u2192";
        const sep = () => { const s = document.createElement("span"); s.className = "sm-r-sep"; return s; };
        bar.append(side("from"), arrow, side("to"), sep(),
            toggle("links", distance ? "Nearest links" : "Neighbor links", p.links,
                distance ? "A line from each cell to the nearest cell it was measured to" : "A line for each neighbor pair the step counted"));
        if (!distance) bar.append(toggle("density", "Density", p.density, "Neighbor pairs per area: it follows how crowded the tissue is"));
        else if (p.to) bar.append(toggle("density", "Density", p.density,
            "Cells near the nearest " + p.to + ", per area: it follows how crowded the tissue is"));
        if (distance && p.to) {
            const seg = document.createElement("span");
            seg.className = "sm-r-seg";
            seg.setAttribute("role", "group");
            seg.setAttribute("aria-label", "Color scale");
            ["linear", "log"].forEach((mode) => {
                const b = document.createElement("button");
                b.type = "button";
                b.textContent = mode === "log" ? "Log" : "Linear";
                b.setAttribute("aria-pressed", String((p.scale || "linear") === mode));
                b.addEventListener("click", () => { if ((p.scale || "linear") !== mode) change({ scale: mode }); });
                seg.append(b);
            });
            bar.append(seg);
        }
        bar.append(sep());
        return bar;
    }

    // -- Cell polarization: the notebook's controls for its arrows, on the viewer --------------------------------
    //
    // The marker, Toward and Cells read the arrows again; Arrows | Heatmap | Both and the colour restyle; the sliders
    // restyle the arrows at once (an event Cell Explorer's layer hears) and are kept on release
    // (`/api/overlay/polar`).

    const TUNE = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" ' +
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/>' +
        '<circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/></svg>';

    function polarBar(overlay, node) {
        const p = overlay.polar;
        const colors = p.colors || {};
        const choices = (p.choices || []).slice();
        const bar = document.createElement("span");
        bar.className = "sm-r-pair";

        async function change(patch) {
            closePick();
            node.classList.add("is-busy");
            try {
                const response = await fetch(url("/plugins/scimap/api/overlay/polar"), { method: "POST",
                    headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch) });
                const answer = await response.json();
                if (!response.ok || !answer.overlay) throw new Error(answer.message || "The polarization could not be changed.");
                card(answer.overlay, true);
                if (window.PlexoraAgentBridge) colour(3);
            } catch (err) {
                node.classList.remove("is-busy");
                if (window.PlexoraToast && window.PlexoraToast.show) window.PlexoraToast.show({ title: err.message || String(err), tone: "warning" });
            }
        }

        const chooser = (label, value, color, tip, title, items, onPick) => {
            const b = document.createElement("button");
            b.type = "button";
            b.className = "sm-r-side";
            b.setAttribute("aria-haspopup", "menu");
            b.setAttribute("aria-expanded", "false");
            b.setAttribute("aria-label", tip + ": " + label + ". Change");
            b.title = "Change " + tip;
            const dot = document.createElement("span");
            dot.className = "sm-r-dot";
            if (color) dot.style.background = color;
            const name = document.createElement("span");
            name.textContent = label;
            if (color !== false) b.append(dot);
            b.append(name);
            b.insertAdjacentHTML("beforeend", '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
                'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>');
            b.addEventListener("click", () => pick(b, title, items, value, onPick));
            return b;
        };
        // `to`: what the marker points toward (a marker, or a cell type); `from`: the cells it is read in (a cell
        // type of the step's Cell labels), all cells when none.
        const towards = (p.towards || []).slice();
        const side = (key) => {
            const value = p[key] || null;
            if (key === "to") {
                const items = towards.map((c) => ({ value: c, label: c, color: colors[c] }));
                return chooser(value || "Strongest pair", value, value ? (colors[value] || false) : false, "Toward",
                    "Toward", items, (v) => change({ to: v }));
            }
            const every = "All cells";
            const items = [{ value: null, label: every }].concat(choices.map((c) => ({ value: c, label: c, color: colors[c] })));
            return chooser(value || every, value, value ? colors[value] : null, "Cells", "Cells", items,
                (v) => change({ from: v }));
        };
        const segmented = (label, options, value, key) => {
            const seg = document.createElement("span");
            seg.className = "sm-r-seg";
            seg.setAttribute("role", "group");
            seg.setAttribute("aria-label", label);
            options.forEach(([mode, text, tip]) => {
                const b = document.createElement("button");
                b.type = "button";
                b.textContent = text;
                b.title = tip;
                b.setAttribute("aria-pressed", String(value === mode));
                b.addEventListener("click", () => { if (value !== mode) change({ [key]: mode }); });
                seg.append(b);
            });
            return seg;
        };
        const sep = () => { const s = document.createElement("span"); s.className = "sm-r-sep"; return s; };
        const markers = (p.markers || []).map((m) => ({ value: m, label: m }));
        bar.append(chooser(p.marker, p.marker, false, "Marker", "Marker", markers, (v) => change({ marker: v })));
        if (p.tested) {
            const arrow = document.createElement("span");
            arrow.className = "sm-r-arrow";
            arrow.setAttribute("aria-hidden", "true");
            arrow.textContent = "\u2192";
            bar.append(arrow, side("to"));
            if (choices.length) bar.append(side("from"));
        }
        bar.append(sep(), segmented("Layers", [["vectors", "Vectors", "One arrow per cell, or the mean of a square when zoomed out"],
            ["heat", "Heatmap", "The cells coloured, without arrows"], ["both", "Both", "The cells coloured, with arrows"]],
        p.layers || "vectors", "layers"));
        if (p.tested) {
            bar.append(segmented("Color", [["toward", "Toward", "The cosine to the neighbors carrying the Toward choice: red toward, blue away"],
                ["strength", "Strength", "How strongly the marker gathers to one side"]], p.color || "toward", "color"));
        }
        const tune = document.createElement("button");
        tune.type = "button";
        tune.className = "sm-r-tune";
        tune.innerHTML = TUNE;
        tune.title = "Arrow scale, opacity and minimum strength";
        tune.setAttribute("aria-label", "Arrow scale, opacity and minimum strength");
        tune.setAttribute("aria-haspopup", "dialog");
        tune.setAttribute("aria-expanded", "false");
        tune.addEventListener("click", () => tunePop(tune, p, change));
        bar.append(tune, sep());
        return bar;
    }

    /** The three arrow sliders over the bar: each restyles the arrows while dragged, and is kept on release. */
    function tunePop(anchor, p, change) {
        const open = document.getElementById("sm_viewer_pick");
        const same = open && open.__anchor === anchor;
        closePick();
        if (same) return;
        const pop = document.createElement("div");
        pop.id = "sm_viewer_pick";
        pop.className = "sm-r-tunepop";
        pop.setAttribute("role", "dialog");
        pop.setAttribute("aria-label", "Arrows");
        const head = document.createElement("div");
        head.className = "sm-r-pick-title";
        head.textContent = "Arrows";
        head.title = "Min. strength is a share of the image's strong end. Zoomed out, an arrow is the mean of a square.";
        pop.append(head);
        const live = (key, value) => window.dispatchEvent(new CustomEvent("plexora:annotation-layer-style",
            { detail: { id: "arrows", style: { [key]: value } } }));
        const row = (key, label, min, max, step, value) => {
            const line = document.createElement("div");
            line.className = "sm-r-tunerow";
            const name = document.createElement("span");
            name.textContent = label;
            line.append(name);
            const commit = (v) => { if (Number(v) !== Number(p[key])) change({ [key]: Number(v) }); };
            if (typeof window.PlexoraSlider === "function") {
                const slider = new window.PlexoraSlider(null, { mode: "single", min, max, step, value, decimals: 2,
                    ariaLabel: label, onInput: (v) => live(key, Number(v)), onChange: (v) => commit(v) });
                line.append(slider.el);
            } else {
                const input = document.createElement("input");
                input.type = "range";
                Object.assign(input, { min, max, step, value });
                input.setAttribute("aria-label", label);
                input.addEventListener("input", () => live(key, Number(input.value)));
                input.addEventListener("change", () => commit(input.value));
                line.append(input);
            }
            pop.append(line);
        };
        row("scale", "Length", 0.25, 4, 0.05, p.scale == null ? 1 : p.scale);
        row("opacity", "Opacity", 0.1, 1, 0.05, p.opacity == null ? 0.9 : p.opacity);
        row("min", "Min. strength", 0, 1, 0.01, p.min || 0);
        document.body.append(pop);
        const r = anchor.getBoundingClientRect();
        pop.style.left = Math.max(8, Math.min(window.innerWidth - pop.offsetWidth - 8, r.left + r.width / 2 - pop.offsetWidth / 2)) + "px";
        pop.style.bottom = (window.innerHeight - r.top + 8) + "px";
        pop.__anchor = anchor;
        anchor.setAttribute("aria-expanded", "true");
        pop.__away = (e) => { if (!pop.contains(e.target) && e.target !== anchor && !anchor.contains(e.target)) closePick(); };
        pop.__key = (e) => { if (e.key === "Escape") { e.stopPropagation(); closePick(); anchor.focus(); } };
        document.addEventListener("pointerdown", pop.__away, true);
        document.addEventListener("keydown", pop.__key, true);
    }

    async function arrive() {
        const here = project();
        if (!here) return;
        // The image last open in the viewer: the notebook's tissue plots start
        // on it when it belongs to their data (scimapImagePick.js).
        try { window.localStorage.setItem("plexora.scimap.viewerProject", here); } catch (err) { /* a preference */ }
        // A deleted notebook's notes are gone before either card is considered.
        await pruned;
        // Sent here from the notebook to draw regions: the way back, whether or not a step is being viewed.
        let drawing = null;
        try { drawing = JSON.parse(window.sessionStorage.getItem(DRAW_KEY) || "null"); } catch (err) { drawing = null; }
        if (drawing && drawing.project === here && Date.now() - (drawing.at || 0) < 6 * 60 * 60 * 1000) {
            card({ kind: "draw", notebook_id: drawing.notebook_id, title: "Drawing ROIs",
                rest: " · for " + (drawing.title || "the notebook") + ". They join when you go back." }, true);
            return;
        }
        // Sent here to watch the assistant gate: shown here at once, and the way back.
        let live = null;
        try { live = JSON.parse(window.sessionStorage.getItem(LIVE_KEY) || "null"); } catch (err) { live = null; }
        if (live && (live.projects || []).indexOf(here) >= 0 && Date.now() - (live.at || 0) < NOTE_AGE) {
            card({ kind: "live", notebook_id: live.notebook_id, title: "Live gating", rest: " · for " + (live.title || "the notebook") }, true);
            if (window.PlexoraAgentPanel && window.PlexoraAgentPanel.watch) window.PlexoraAgentPanel.watch();
            return;
        }
        // Sent here from the notebook to gate: Done goes back, on every image of the notebook's data.
        let gating = null;
        try { gating = JSON.parse(window.sessionStorage.getItem(GATING_KEY) || "null"); } catch (err) { gating = null; }
        if (gating && (gating.projects || []).indexOf(here) >= 0 && Date.now() - (gating.at || 0) < 6 * 60 * 60 * 1000) {
            card({ kind: "gating", notebook_id: gating.notebook_id, stage: gating.stage, title: "Gating",
                cell: gating.cell || null,
                rest: gating.cell
                    ? " · for " + (gating.cell_name || "Cell types") + " in " + (gating.title || "the notebook") +
                        ". Done recomputes the cell types with your gates."
                    : " · for " + (gating.title || "the notebook") + (gating.step ? ", step " + gating.step : "") +
                        ". Your gates go back with you." }, true);
            if (gating.marker && gating.marker_project === here) openMarker(gating);
            return;
        }
        let overlay = null;
        try {
            const response = await fetch(url("/plugins/scimap/api/overlay"));
            if (!response.ok) return;
            overlay = (await response.json()).overlay;
        } catch (err) {
            return;
        }
        if (!overlay || (overlay.projects || []).indexOf(here) < 0) return;
        const ready = await whenReady(30000);
        const coloured = ready && overlay.column !== null ? await colour(8) : false;
        card(overlay, coloured || overlay.kind === "selection" ? coloured : false);
        return coloured ? overlay : null;
    }

    /** The gating card's Done: the notebook's guided step of gating marked done (workflow op `done`), so its
     *  Next moves on. The way back works whatever the server says; the step's own Done gating is there too. */
    /** Back to analysis with no gate changed since the viewer route was chosen on the way here: the stage's
     *  route goes back to what it was (scimapWorkflow `rememberRoute`). Gates changed: the route stays. */
    const ROUTE_UNDO = "plexora:scimap-route-undo";
    async function undoRoute(overlay) {
        let note = null;
        try {
            note = JSON.parse(window.sessionStorage.getItem(ROUTE_UNDO) || "null");
            window.sessionStorage.removeItem(ROUTE_UNDO);
        } catch (err) { return; }
        if (!note || !overlay || note.notebook !== overlay.notebook_id || (overlay.stage && note.stage !== overlay.stage)
            || Date.now() - (note.at || 0) > NOTE_AGE) return;
        try {
            const r = await fetch(url("/plugins/scimap/api/stamp?notebook=" + encodeURIComponent(note.notebook)));
            if ((await r.json()).gates !== note.gates) return;
            const ops = [{ op: "choose", stage: note.stage, option: note.was }];
            if (note.was && note.done) ops.push({ op: "done", stage: note.stage });
            await fetch(url("/plugins/scimap/api/notebooks/" + encodeURIComponent(note.notebook) + "/workflow"), {
                method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ops }),
            });
        } catch (err) { /* the route stays chosen; the stage card still offers every way */ }
    }

    async function gatingDone(overlay) {
        try { window.sessionStorage.removeItem(GATING_KEY); } catch (err) { /* it expires */ }
        try { window.sessionStorage.removeItem(ROUTE_UNDO); } catch (err) { /* it expires */ }
        if (overlay.cell && overlay.notebook_id) {
            // From a Cell types step's Edit gates: the notebook recomputes that step (scimapWorkspace.afterRegate).
            try {
                window.sessionStorage.setItem(REGATE_KEY, JSON.stringify({ notebook_id: overlay.notebook_id,
                    cell: overlay.cell, at: Date.now() }));
            } catch (err) { /* the step says its gates changed; Rerun is there */ }
        }
        if (!overlay.stage || !overlay.notebook_id) return;
        try {
            await fetch(url("/plugins/scimap/api/notebooks/" + encodeURIComponent(overlay.notebook_id) + "/workflow"), {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ ops: [{ op: "done", stage: overlay.stage }] }),
            });
        } catch (err) { /* the notebook's Next still offers Done gating */ }
    }

    /** The gate Edit gates asked for (the first marker overlaid on the notebook's map), opened once on the image
     *  it was asked for: Thresholding's own marker setter, through the bridge, as an agent's set_active_marker. */
    async function openMarker(gating) {
        try {
            const kept = Object.assign({}, gating, { marker: null, marker_project: null });
            window.sessionStorage.setItem(GATING_KEY, JSON.stringify(kept));
        } catch (err) { /* it is asked again on this image only */ }
        if (!(await whenReady(30000))) return;
        // The tool opens with the page (?tool=gating) but a moment after it is ready.
        for (let i = 0; i < 40; i += 1) {
            try {
                await window.PlexoraAgentBridge.run("set_active_marker", { marker: gating.marker });
                return;
            } catch (err) {
                if (/not a marker Thresholding can gate/.test(String(err && err.message))) return;
                await new Promise((r) => setTimeout(r, 400));
            }
        }
    }

    /** Cell Explorer may put back the project's own column once it has finished loading, after the first ask: a
     *  second ask once the image is set up keeps the step's colours on screen. */
    async function colourAgain(overlay) {
        if (!overlay) return;
        await new Promise((r) => setTimeout(r, 1500));
        await colour(4);
    }

    // View data's "View in tissue" (scimapDataSpatial.js): one cell to centre on, for this project, once.
    const FOCUS_KEY = "plexora:scimap-focus";
    async function focusCell() {
        let note = null;
        try { note = JSON.parse(window.sessionStorage.getItem(FOCUS_KEY) || "null"); } catch (err) { note = null; }
        if (!note || note.project !== project() || Date.now() - (note.t || 0) > 120000) return;
        window.sessionStorage.removeItem(FOCUS_KEY);
        if (!(await whenReady(30000))) return;
        for (let i = 0; i < 8; i += 1) {
            try {
                await window.PlexoraAgentBridge.run("focus_cell", { x: note.x, y: note.y, width: note.width || 200 });
                return;
            } catch (err) {
                await new Promise((r) => setTimeout(r, 400));
            }
        }
    }

    // A notebook map's share button (scimapWorkspace.openMapInViewer): the image as the map showed it -- its
    // channels (colour and window), how the cells are drawn, and the box it looked at -- for this project, once.
    // Through the agent bridge's own commands, run here as a launch link's are (no lease: the user's view after).
    const HANDOFF_KEY = "plexora:scimap-handoff";
    async function applyHandoff() {
        let note = null;
        try { note = JSON.parse(window.sessionStorage.getItem(HANDOFF_KEY) || "null"); } catch (err) { note = null; }
        if (!note || note.project !== project() || Date.now() - (note.t || 0) > 120000) return;
        window.sessionStorage.removeItem(HANDOFF_KEY);
        if (!(await whenReady(30000))) return;
        const run = async (type, args) => {
            for (let i = 0; i < 8; i += 1) {
                try { return await window.PlexoraAgentBridge.run(type, args); } catch (err) { await new Promise((r) => setTimeout(r, 400)); }
            }
            return null;
        };
        if (Array.isArray(note.channels) && note.channels.length) await run("set_channels", { channels: note.channels, mode: "replace" });
        if (note.cells) await run("set_cell_render_mode", { mode: note.cells });
        const v = note.view;
        if (v && [v.x, v.y, v.width, v.height].every(Number.isFinite) && v.width > 0 && v.height > 0) {
            await run("fit_region", { x: v.x, y: v.y, width: v.width, height: v.height });
        }
    }

    // Whether this page stepped its image back for a pair: only then is it put back.
    let dimmed = false;

    /** The viewer's image layer at `opacity` (1: as it was). */
    async function dimImage(opacity, run) {
        dimmed = opacity < 1;
        const call = run || ((type, args) => window.PlexoraAgentBridge.run(type, args));
        try {
            const state = await call("get_state", {});
            const image = ((state && state.layers) || []).find((layer) => layer.kind === "image");
            if (image) await call("set_layer_opacity", { layer_id: image.id, opacity });
        } catch (err) { /* the image stays as it is */ }
    }

    // The gating being watched is over: the card says so.
    window.addEventListener("plexora:agent-state-changed", (event) => {
        const said = (event.detail || {}).payload || {};
        const node = document.getElementById("sm_viewer_return");
        if (said.event !== "finished" || !node || node.dataset.kind !== "live") return;
        node.querySelector(".sm-r-title").textContent = "Gating is done";
        node.querySelector(".sm-r-rest").textContent = " · the notebook goes on";
    });

    const land = () => {
        arrive().then((shown) => applyHandoff().then(() => colourAgain(shown)), applyHandoff);
        focusCell();
    };
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", land);
    else land();
    // The router keeps the viewer alive (hidden) behind other pages: the card
    // leaves with it and comes back with it.
    window.addEventListener("plexora:viewer-hidden", () => remove(false));
    window.addEventListener("plexora:viewer-shown", () => {
        window.__scimapReturnShown = (window.__scimapReturnShown || 0) + 1;
        land();
    });
})();
