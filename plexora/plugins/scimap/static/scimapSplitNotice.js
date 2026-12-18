// On every viewer page: an image whose cells a notebook split into tissue pieces says so.
//
// Separate samples (server/pieceprojects.py) gives each piece a viewer project of its own, copied from the
// image's, and records the split on the image's project (`splitInto`). Opened after that, the image is still
// a project of its own, but gates and regions set on it no longer reach the pieces, which is where its cells
// are gated and analysed now (owner, 2026-12-17: the original should say it has been split). A pill at the
// top of the image says so and opens the pieces; closed, it stays away for this tab until the gating panel is
// opened on the image, the one place a person would otherwise work on it in vain.
(function () {
    "use strict";
    if (typeof window === "undefined" || window.__scimapSplitNotice) return;
    window.__scimapSplitNotice = true;

    const HIDDEN_KEY = "plexora:scimap-split-hidden";
    const ID = "sm_split_notice";

    function url(path) {
        return typeof window.plexoraUrl === "function" ? window.plexoraUrl(path) : path;
    }

    function project() {
        return (window.flaskVariables && window.flaskVariables.datasource) ||
            (document.body && document.body.dataset && document.body.dataset.plexoraDatasource) || "";
    }

    function hidden() {
        try {
            return JSON.parse(window.sessionStorage.getItem(HIDDEN_KEY) || "[]");
        } catch (err) { return []; }
    }

    function hide(name) {
        try {
            const list = hidden().filter((n) => n !== name).concat([name]);
            window.sessionStorage.setItem(HIDDEN_KEY, JSON.stringify(list.slice(-50)));
        } catch (err) { /* shown again next load */ }
    }

    const STYLE = `
#${ID}{position:fixed;right:16px;top:58px;z-index:940;display:flex;align-items:center;gap:10px;
 height:38px;padding:0 5px 0 14px;box-sizing:border-box;max-width:calc(100vw - 420px);width:max-content;border-radius:999px;
 color:var(--text-primary,#eef1f6);font:13px 'Source Sans Pro','Source Sans 3',system-ui,sans-serif;
 -webkit-backdrop-filter:blur(18px) saturate(170%) brightness(1.05);backdrop-filter:blur(18px) saturate(170%) brightness(1.05);
 background:linear-gradient(180deg,rgba(34,40,52,.66),rgba(12,16,22,.62) 70%);border:1px solid rgba(255,255,255,.16);
 box-shadow:inset 0 1px 0 rgba(255,255,255,.16),0 8px 24px rgba(0,0,0,.32)}
#${ID} .sm-s-text{min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#${ID} .sm-s-title{font-weight:600}
#${ID} .sm-s-rest{color:var(--text-secondary,#aab3c2)}
#${ID} button{font:inherit;cursor:pointer;flex:none;display:inline-flex;align-items:center;justify-content:center;color:inherit}
#${ID} .sm-s-open{height:28px;padding:0 12px;border-radius:999px;font-size:12px;font-weight:600;
 background:rgba(255,255,255,.12);border:1px solid rgba(255,255,255,.2)}
#${ID} .sm-s-open:hover{background:rgba(255,255,255,.18);border-color:rgba(255,255,255,.3)}
#${ID} .sm-s-close{width:28px;height:28px;border-radius:999px;border:0;background:transparent;color:var(--text-secondary,#aab3c2)}
#${ID} .sm-s-close:hover{background:rgba(255,255,255,.1);color:var(--text-primary,#eef1f6)}
#${ID} button:focus-visible{outline:2px solid var(--accent-channel,#38bdf8);outline-offset:2px}`;

    const CLOSE = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>';

    /** The sentence the pill says: "Split into 5 tissue pieces". */
    function title(split) {
        const n = (split.pieces || []).length;
        return "Split into " + n + " tissue piece" + (n === 1 ? "" : "s");
    }

    function go(name) {
        const href = url(encodeURIComponent(name));
        // Through the router, which hands a cross-project link to the browser (datasetNav.go does the same).
        if (window.PlexoraRouter && typeof window.PlexoraRouter.go === "function") window.PlexoraRouter.go(href);
        else window.location.href = href;
    }

    /** At the top right of the image (the viewer without its sidebars): clear of the menu bar, and of the
     *  image's own notes at its top left (its name, Thresholding's marker and keys). */
    function place(node) {
        if (!node || !node.isConnected) return;
        const el = document.getElementById("openseadragon_wrapper") || document.getElementById("openseadragon");
        const r = el && el.getBoundingClientRect();
        if (!r || !(r.width > 0)) return;
        node.style.right = Math.round(Math.max(window.innerWidth - r.right, 0) + 12) + "px";
        // Under the dataset's navigator (datasetNav.js), which sits there too on an image of a dataset.
        const nav = document.querySelector(".dataset-nav");
        const n = nav && !nav.hidden ? nav.getBoundingClientRect() : null;
        const below = n && n.height > 0 && n.right > r.right - 40 ? n.bottom + 8 : Math.max(r.top, 0) + 12;
        node.style.top = Math.round(below) + "px";
    }

    function show(name, split) {
        const old = document.getElementById(ID);
        if (old) old.remove();
        if (!document.getElementById(ID + "_style")) {
            const style = document.createElement("style");
            style.id = ID + "_style";
            style.textContent = STYLE;
            document.head.appendChild(style);
        }
        const node = document.createElement("div");
        node.id = ID;
        node.setAttribute("role", "status");
        const text = document.createElement("span");
        text.className = "sm-s-text";
        const strong = document.createElement("span");
        strong.className = "sm-s-title";
        strong.textContent = title(split);
        const rest = document.createElement("span");
        rest.className = "sm-s-rest";
        rest.textContent = " · gates and regions set here do not reach them";
        text.append(strong, rest);
        const pieces = (split.pieces || []).map((p) => p.title || p.project);
        const by = (split.by || []).length ? " by " + split.by.join(", ") : "";
        node.title = "This image's cells were split" + by + " into " + pieces.join(", ") +
            ". Each piece is gated and analysed in its own project.";
        const open = document.createElement("button");
        open.type = "button";
        open.className = "sm-s-open";
        open.textContent = "Open the pieces";
        open.addEventListener("click", () => {
            const first = (split.pieces || [])[0];
            if (first) go(first.project);
        });
        const close = document.createElement("button");
        close.type = "button";
        close.className = "sm-s-close";
        close.setAttribute("aria-label", "Stay on this image");
        close.title = "Stay on this image";
        close.innerHTML = CLOSE;
        close.addEventListener("click", () => {
            hide(name);
            node.remove();
        });
        node.append(text, open, close);
        document.body.appendChild(node);
        place(node);
        // The navigator comes once the dataset is read, after the page: placed again as it lands.
        for (const wait of [400, 1500, 4000]) setTimeout(() => place(node), wait);
    }

    window.addEventListener("resize", () => place(document.getElementById(ID)));

    let found = null;

    async function arrive() {
        const name = project();
        if (!name) return;
        try {
            const response = await fetch(url("/plugins/scimap/api/split?project=" + encodeURIComponent(name)),
                { credentials: "same-origin" });
            if (!response.ok) return;
            const body = await response.json();
            found = body && body.split && (body.split.pieces || []).length ? body.split : null;
        } catch (err) { return; }
        if (found && hidden().indexOf(name) === -1) show(name, found);
    }

    // Gating opened on the split image: said again, even after it was closed.
    window.addEventListener("plexora:tool-shown", (event) => {
        const tool = event && event.detail && event.detail.name;
        if (found && tool === "gating" && !document.getElementById(ID)) show(project(), found);
    });

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", arrive);
    else arrive();
}());
