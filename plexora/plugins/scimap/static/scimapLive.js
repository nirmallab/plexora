// Gates being set on the images, watched from the notebook: the viewer itself in a frame under the step (`?watch=1`:
// the tissue and the agent's card, views/agentPanel.js), for as long as it goes on. The same run can be watched in the
// full viewer, which has the way back (scimapViewerReturn.js).
window.ScimapLive = (function () {
    "use strict";

    const { h, icon } = window.ScimapDom;
    const NOTE = "plexora:scimap-live";
    // An image being gated is watched at least this long before the view moves on to another.
    const STAY_MS = 6000;
    const ACTIVE = new Set(["profiling", "gating", "checking"]);

    /** The card for `item` (`{projects}`, the one it starts on first); its `smLive` has `show(projects)`, `close()`. */
    function view(ws, item) {
        let projects = [], at = null, since = 0, images = {};
        const where = h("span.sm-live-where");
        const cover = h("div.sm-live-cover", { role: "status" }, h("span.sm-as-pulse", { "aria-hidden": "true" }), "Opening the image");
        const frame = h("iframe.sm-live-frame", { title: "Gating on the image", tabindex: "-1" });
        const open = h("button.sm-btn.sm-btn-sm", { type: "button", "data-tooltip": "The run goes on. A button there brings you back.",
            onclick: () => {
                ws.leaveReturn();
                try {
                    window.sessionStorage.setItem(NOTE, JSON.stringify({ notebook_id: ws.notebookId, title: ws.view.notebook.title,
                        projects, at: Date.now() }));
                } catch (err) { /* the viewer opens without its card */ }
                ws.go(ws.viewerHref(at));
            } }, icon("image", "xs"), h("span", null, "Watch in the viewer"));
        const node = h("section.sm-live", { "aria-label": "Gating on the image, live" },
            h("div.sm-live-head", null, h("strong", null, "Gating on the image"), where, h("span.sm-spacer"), open),
            h("div.sm-live-stage", null, frame, cover));

        const paint = () => {
            const done = projects.filter((p) => images[p] && !ACTIVE.has(images[p].state) && images[p].state !== "queued").length;
            where.textContent = at + (projects.length > 1 ? " · " + done + " of " + projects.length + " images done" : "");
        };
        const go = (project) => {
            if (at === project) return;
            const first = at === null;
            at = project;
            since = Date.now();
            cover.classList.remove("is-gone");
            const href = ws.viewerHref(project, "watch=1");
            // Replaced, not visited: Back leaves the notebook, not one image of this.
            if (first) frame.src = href; else frame.contentWindow.location.replace(href);
            paint();
        };
        const heard = (e) => {
            if (e.source !== frame.contentWindow || e.origin !== window.location.origin || !e.data || e.data.type !== "plexora:watch") return;
            if (e.data.project !== at) return;
            // The image alone says little: shown once the run's own card is beside it, or has kept us waiting.
            if (e.data.card) cover.classList.add("is-gone");
            else setTimeout(() => cover.classList.add("is-gone"), 8000);
            if (e.data.images) images = e.data.images;
            paint();
            // This image is done and another is at work: go on to it.
            const here = images[at];
            const next = here && !ACTIVE.has(here.state) && projects.find((p) => images[p] && ACTIVE.has(images[p].state));
            if (next && Date.now() - since > STAY_MS) go(next);
        };
        window.addEventListener("message", heard);

        node.smLive = {
            show(given) {
                if (!given || !given.length || JSON.stringify(given) === JSON.stringify(projects)) return;
                projects = given.slice();
                images = {};
                if (!projects.includes(at)) go(projects[0]); else paint();
            },
            close() {
                window.removeEventListener("message", heard);
                node.style.height = node.getBoundingClientRect().height + "px";
                void node.offsetHeight;
                node.classList.add("is-leaving");
                node.style.height = "0px";
                setTimeout(() => node.remove(), 420);
            },
        };
        node.smLive.show(item.projects);
        return node;
    }

    return { view };
})();
