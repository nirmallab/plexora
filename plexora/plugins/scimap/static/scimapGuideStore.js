// Where an Analyze notebook's guide comes from, on the notebook page and on
// every viewer page.
//
// Core's PlexoraGuide asks a provider for a guide, its state (what is done,
// evaluated on the server from the notebook) and the saved progress, and hands
// it the progress to keep. This is that provider, over the notebook's
// /guide routes. It is loaded on viewer pages too, so a guide that sends the
// user to the tissue carries on there and back: on the viewer it also says
// where the viewer's parts are, and asks for the state every two seconds while
// a step there is waiting for something to happen.
(function () {
    "use strict";
    if (typeof window === "undefined" || window.__scimapGuideStore) return;
    window.__scimapGuideStore = true;

    const PROVIDER = "scimap";
    const VIEWER = "viewer";
    const RETURN_KEY = "plexora:scimap-return";
    const POLL_MS = 2000;

    function url(path) {
        return typeof window.plexoraUrl === "function" ? window.plexoraUrl(path) : path;
    }

    function guideUrl(ref, rest) {
        return url("/plugins/scimap/api/notebooks/" + encodeURIComponent(ref) + "/guide" + (rest || ""));
    }

    async function call(method, path, body) {
        const init = { method, headers: {} };
        if (body !== undefined) {
            init.headers["Content-Type"] = "application/json";
            init.body = JSON.stringify(body);
        }
        const response = await fetch(path, init);
        let payload = null;
        try { payload = await response.json(); } catch (err) { payload = null; }
        if (!response.ok || (payload && payload.success === false)) {
            const error = new Error((payload && (payload.message || payload.error)) || ("HTTP " + response.status));
            error.status = response.status;
            throw error;
        }
        return payload || {};
    }

    const provider = {
        catalog: (ref) => call("GET", guideUrl(ref)),
        load: (ref, guideId) => call("GET", guideUrl(ref, "/" + encodeURIComponent(guideId))),
        save: (ref, ops) => call("PUT", guideUrl(ref), { ops }),
        state: (ref) => call("GET", guideUrl(ref, "/state")).then((a) => a.state),
    };

    // -- the viewer page --------------------------------------------------------

    const VIEWER_ANCHORS = {
        "viewer.canvas": "#openseadragon_wrapper",
        "viewer.return": "#sm_viewer_return",
        "gating.marker": "#gate_marker_select",
        "gating.slider": "#gate_slider",
        "gating.distribution": "#gate_distribution_plot",
    };

    function onViewer() {
        return Boolean(document.getElementById("openseadragon_wrapper"));
    }

    function backHref(ref) {
        try {
            const note = JSON.parse(window.sessionStorage.getItem(RETURN_KEY) || "null");
            if (note && note.notebook_id === ref && note.href) return note.href;
        } catch (err) { /* the plain address below */ }
        return url("/plugins/scimap/notebook/" + encodeURIComponent(ref));
    }

    function go(href) {
        if (window.PlexoraRouter && typeof window.PlexoraRouter.go === "function") window.PlexoraRouter.go(href);
        else window.location.href = href;
    }

    function visible(el) {
        return Boolean(el && el.isConnected && (el.offsetParent !== null || getComputedStyle(el).position === "fixed"));
    }

    function viewerHost(guide) {
        return {
            active: () => onViewer() && !document.documentElement.classList.contains("plx-viewer-hidden"),
            mount: () => document.body,
            root: () => document.body,
            resolve: (target) => {
                if (!target) return null;
                const sel = VIEWER_ANCHORS[target.anchor];
                const el = sel ? document.querySelector(sel) : (target.guide ? document.querySelector('[data-guide="' + target.guide + '"]') : null);
                return visible(el) ? el : null;
            },
            reveal: () => null,
            // The viewer's own floating controls (legend, scale bar, docks)
            // stay readable: the card goes around them.
            obstacles: () => Array.from(document.querySelectorAll(
                "#sm_viewer_return, .plx-menu, .dropdown-menu.show, [data-viewer-furniture], [data-canvas-dock]"))
                .filter((el) => visible(el) && !el.closest(".plx-guide-card")),
            // Off the tool panels on the left: a card about the image belongs
            // over the image, and one about a panel sits beside it, never on it.
            insets: () => {
                const nav = document.querySelector("nav.navbar, header.plx-navbar, #navbar");
                const side = document.getElementById("viewer_sidebar");
                const left = side && side.offsetWidth ? Math.max(0, side.getBoundingClientRect().right) : 0;
                return { top: nav ? Math.max(0, nav.getBoundingClientRect().bottom) : 0, right: 0, bottom: 0, left };
            },
            travel: (toHost) => {
                const s = guide.session && guide.session();
                if (toHost === VIEWER || !s || s.provider !== PROVIDER) return null;
                return { text: "This part of the guide is in the notebook.", label: "Back to the notebook", go: () => go(backHref(s.ref)) };
            },
            pillMount: () => null,
            z: 980,
        };
    }

    // While a step on the viewer waits for something to happen there (a gate
    // saved), the viewer has no notebook view to bring the news: ask.
    let pollTimer = null;
    function poll(guide) {
        clearTimeout(pollTimer);
        const s = guide.session && guide.session();
        const step = s && s.stepInfo;
        if (!onViewer() || !s || s.provider !== PROVIDER || s.hidden || !step || step.host !== VIEWER ||
            !(step.complete && step.complete.has_when)) return;
        pollTimer = setTimeout(async () => {
            try {
                const state = await provider.state(s.ref);
                if (state) guide.push(PROVIDER, s.ref, state);
            } catch (err) { /* the next tick asks again */ }
            poll(guide);
        }, POLL_MS);
    }

    function register(guide) {
        guide.provider(PROVIDER, provider);
        if (onViewer()) {
            guide.host(VIEWER, viewerHost(guide));
            guide.on("step", () => poll(guide));
            guide.on("show", () => poll(guide));
            // A gate saved in the viewer: ask at once rather than at the next tick.
            window.addEventListener("plexora:agent-state-changed", (e) => {
                const kind = e && e.detail && (e.detail.kind || (e.detail.payload && e.detail.payload.kind));
                if (kind === "gating.saved") guide.signal("gating.saved", e.detail);
            });
            // A guide the notebook left running carries on here (the session
            // note says which, and on which step).
            guide.resume().then(() => poll(guide));
        }
    }

    // Core's guide scripts are deferred and run after this one: hand the
    // registration to its ready queue (an array until guide.js has run).
    if (window.PlexoraGuide) register(window.PlexoraGuide);
    else (window.PlexoraGuideReady = window.PlexoraGuideReady || []).push(register);
})();
