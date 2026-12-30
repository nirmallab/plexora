// The Analyze notebook's side of a guided analysis.
//
// Core's PlexoraGuide walks a guide: the ring, the card, Next and Previous,
// and the progress saved through the provider (scimapGuideStore.js). This file
// tells it where things are on the notebook page, and gives the notebook its
// ways into a guide: the header's Guide button and its browser, the offer in an
// empty notebook, a step's "Guide me through", and the compass on each tool.
//
// A target is a name ("cell.run" of the step bound to "@add"), never an
// element: the notebook replaces a step's node whenever the step changes, so
// every lookup starts again from the page as it is now.
window.ScimapGuide = (function () {
    "use strict";

    const HOST = "scimap.notebook";
    const PROVIDER = "scimap";
    const { h, icon, button } = window.ScimapDom;

    let ws = null;
    let unhost = null;
    let catalog = null;
    let progress = null;
    let lastView = null;
    let ring = null;

    const core = () => window.PlexoraGuide || null;
    const live = () => Boolean(ws && !ws.destroyed && ws.root && ws.root.isConnected);
    const cells = () => (ws && ws.view && ws.view.notebook && ws.view.notebook.cells) || [];
    const hasResult = (c) => c.state === "done" || c.state === "outdated" || Boolean(c.run && c.run.status === "done");

    // -- where things are -------------------------------------------------------

    /** The step a target means: the one a guide step bound, else the latest of its tool. */
    function cellOf(target, ctx) {
        if (target.cell && typeof target.cell === "string" && target.cell.charAt(0) === "@") {
            const bound = ctx && ctx.bindings && ctx.bindings[target.cell.slice(1)];
            if (bound && cells().some((c) => c.id === bound)) return bound;
        }
        const list = cells();
        if (target.tool) {
            for (let i = list.length - 1; i >= 0; i -= 1) if (list[i].tool === target.tool) return list[i].id;
            return null;
        }
        // No step named: the latest step with a result (the tissue module's "any result").
        for (let i = list.length - 1; i >= 0; i -= 1) if (list[i].tool !== "prepare" && hasResult(list[i])) return list[i].id;
        return null;
    }

    function sectionOf(id) {
        if (!id) return null;
        const held = ws.cellNodes && ws.cellNodes.get(id);
        if (held && held.isConnected) return held;
        return ws.root.querySelector('section.sm-cell[data-cell="' + CSS.escape(id) + '"]');
    }

    function byText(scope, selector, texts) {
        const nodes = Array.from(scope.querySelectorAll(selector));
        for (const text of texts) {
            const hit = nodes.find((n) => !n.disabled && n.offsetParent !== null && text.test((n.textContent || "").trim()));
            if (hit) return hit;
        }
        return null;
    }

    function runButton(section) {
        // A primary that opens a sheet or the setup (`data-opens`) is not where a run starts.
        return section.querySelector("[data-run]:not(:disabled)") || section.querySelector(".sm-run-row .sm-btn-primary:not([data-opens])") ||
            byText(section, "button", [/^Save names$/, /^Save( gate| all)?$/, /^Run again$/, /^Rerun$/, /^Retry$/, /^Run( as v\d+)?$/]);
    }

    const ANCHORS = {
        // A tool's row in the tool list, its step in the guided list, or (Regions,
        // Subset) its button in the top bar.
        // A tool of the Advanced analysis library has no row: the library's link at the end of the tool list, which opens the
        // library (the guide's ring sits under a dialog, so it points at the way in, not at the card).
        "tool": (t) => ws.root.querySelector('.sm-sidebar [data-guide="tool:' + t.tool + '"]') ||
            ws.root.querySelector('.sm-header [data-guide="tool:' + t.tool + '"]') ||
            (((ws.tools || {})[t.tool] || {}).card ? ws.root.querySelector('.sm-sidebar [data-guide="library"]') : null),
        "suggest": (t) => ws.root.querySelector('[data-guide="suggest:' + t.tool + '"]'),
        // The Guide button, at the foot of the plot sidebar.
        "header.guide": () => ws.root.querySelector('[data-guide="header.guide"]'),
        "titlebar.runall": () => byText(ws.root, ".sm-title-actions button", [/^Run all$/]),
        "inspector": () => ws.root.querySelector("aside.sm-inspector"),
        "inspector.section": (t) => ws.root.querySelector('aside.sm-inspector [data-section="' + t.section + '"]') ||
            ws.root.querySelector("aside.sm-inspector"),
        "cell": (t, s) => s,
        "cell.head": (t, s) => s && s.querySelector(".sm-cell-head"),
        "cell.form": (t, s) => s && (s.querySelector(".sm-form") || s.querySelector(".sm-cell-body") || s),
        "cell.field": (t, s) => {
            if (!s) return null;
            const field = s.querySelector('[data-guide="field:' + t.field + '"]');
            // A field under "More settings" is shown before it is pointed at.
            const fold = field && field.closest(".sm-more-body");
            if (fold && fold.hidden) {
                const open = fold.parentNode && fold.parentNode.querySelector(".sm-more");
                if (open) open.click();
            }
            return field || s.querySelector(".sm-form");
        },
        "cell.run": (t, s) => s && runButton(s),
        "cell.result": (t, s) => s && s.querySelector(".sm-result"),
        "cell.figure": (t, s) => s && ((t.panel && s.querySelector('figure.sm-view[data-panel="' + t.panel + '"]')) ||
            s.querySelector("figure.sm-view") || s.querySelector(".sm-result")),
        "cell.foot": (t, s) => s && (s.querySelector(".sm-stepbar") || s.querySelector(".sm-cell-foot") || s),
        // Under the step, outside its card (`smAfter`).
        "cell.next": (t, s) => {
            const places = [s && s.smAfter, s].filter(Boolean);
            for (const p of places) {
                const hit = (t.tool && p.querySelector('[data-guide="next:' + t.tool + '"]')) || p.querySelector(".sm-next")
                    || p.querySelector(".sm-wf-nextblock");
                if (hit) return hit;
            }
            return null;
        },
        "cell.tv": (t, s) => s && (s.querySelector(".sm-stepbar .sm-view-tissue") || s.querySelector(".sm-tv")),
        "cell.menu": (t, s) => s && s.querySelector('.sm-cell-head button[aria-label="Step menu"]'),
        "cell.stale": (t, s) => s && (s.querySelector(".sm-stale") || s.querySelector(".sm-cell-head")),
        // The Gate step's own parts, when the Gate step is in this notebook.
        // The setup page (scimapSetup.js): a page's own content before its entry in the list of pages.
        "setup": (t) => ws.root.querySelector('section[data-guide="' + t.guide + '"]')
            || ws.root.querySelector('[data-guide="' + t.guide + '"]'),
        "gate.auto": (t, s) => s && (s.querySelector(".sm-gate-split") || s.querySelector(".sm-gate")),
        "gate.markers": (t, s) => s && (s.querySelector(".sm-gate-markers") || s.querySelector(".sm-gate")),
        "gate.plot": (t, s) => s && (s.querySelector('[data-guide="gate.plot:' + t.which + '"]') || s.querySelector(".sm-gate")),
        "gate.save": (t, s) => s && (byText(s, ".sm-gate .sm-stepbar button", [/^Appl(y|ied)/]) || s.querySelector(".sm-gate .sm-stepbar [data-run]")),
        "gate.viewer": (t, s) => s && (s.querySelector('[data-guide="gate.viewer"]') || byText(s, "button", [/viewer|on the image/i])),
    };

    function resolve(target, ctx) {
        if (!live() || !target) return null;
        const find = ANCHORS[target.anchor];
        if (!find) return target.guide ? ws.root.querySelector('[data-guide="' + target.guide + '"]') : null;
        const needsCell = target.anchor === "cell" || target.anchor.indexOf("cell.") === 0 || target.anchor.indexOf("gate.") === 0;
        const section = needsCell ? sectionOf(cellOf(target.anchor.indexOf("gate.") === 0 ? { ...target, tool: target.tool || "gate" } : target, ctx)) : null;
        if (needsCell && !section) return null;
        return find(target, section) || null;
    }

    /** Bring a target on screen: unfold its step, show the tool list, open the plot sidebar. */
    async function reveal(target, ctx) {
        if (!live() || !target) return;
        const anchor = target.anchor || "";
        if (anchor === "tool") {
            if (ws.collapsed) ws.toggleSidebar();
            if (ws.search) { ws.search = ""; ws.paintSidebar(); }
        } else if (anchor.indexOf("inspector") === 0 || anchor === "header.guide") {
            if (typeof ws.openInspector === "function") ws.openInspector(target.section);
        } else if (anchor === "cell" || anchor.indexOf("cell.") === 0 || anchor.indexOf("gate.") === 0) {
            const id = cellOf(anchor.indexOf("gate.") === 0 ? { ...target, tool: target.tool || "gate" } : target, ctx);
            const cell = cells().find((c) => c.id === id);
            if (cell && cell.collapsed) await ws.op({ op: "set_collapsed", id, collapsed: false });
        }
        await new Promise((r) => requestAnimationFrame(() => r()));
        const el = resolve(target, ctx);
        if (el && typeof el.scrollIntoView === "function") {
            const smooth = !(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
            el.scrollIntoView({ block: "center", inline: "nearest", behavior: smooth ? "smooth" : "auto" });
        }
    }

    function obstacles() {
        if (!live()) return [];
        return Array.from(ws.root.querySelectorAll(".sm-menu, .sm-popover, .sm-ui-pop, .sm-toast, .sm-scrim, .sm-view-full"))
            .filter((n) => n.offsetParent !== null || getComputedStyle(n).position === "fixed");
    }

    function insets() {
        const head = live() ? ws.root.querySelector(".sm-header") : null;
        return { top: head ? Math.max(0, head.getBoundingClientRect().bottom) : 0, right: 0, bottom: 0, left: 0 };
    }

    function travel(toHost) {
        if (!live() || toHost !== "viewer") return null;
        const list = cells();
        let latest = null;
        for (let i = list.length - 1; i >= 0 && !latest; i -= 1) if (list[i].tool !== "prepare" && hasResult(list[i])) latest = list[i];
        return {
            text: "This part of the guide is in the image viewer.",
            label: "Open the image viewer",
            go: () => (latest ? ws.ctx().viewInViewer(latest.id, {}) : ws.openViewer()),
        };
    }

    // -- the notebook's ways in -------------------------------------------------

    async function refreshCatalog(first) {
        if (!live()) return;
        try {
            // On attach, the catalogue the boot's view brought (once); after that, asked for.
            const brought = first && ws.fresh ? await ws.fresh.catch(() => null) : null;
            if (first && ws) ws.fresh = null;
            const answer = brought && brought.guide_catalog && brought.notebook && brought.notebook.id === ws.notebookId
                ? brought.guide_catalog : await window.ScimapApi.guideCatalog(ws.notebookId);
            catalog = answer.catalog || null;
            progress = answer.progress || null;
        } catch (err) {
            catalog = null;
        }
        paintHeader();
    }

    function activeEntry() {
        if (!progress || !progress.active || !progress.guides) return null;
        return progress.guides[progress.active] || null;
    }

    function guideTitle(id) {
        if (!id) return "";
        if (id.indexOf("tool:") === 0) {
            const tool = ws.tools && ws.tools[id.slice(5)];
            return tool ? tool.name : "This step";
        }
        const g = catalog && (catalog.guides || []).find((x) => x.id === id);
        return g ? g.title : "Guide";
    }

    // The header is drawn before attach() runs, and again on every answer, so
    // these take the workspace they are drawn for.
    function headerButton(workspace) {
        if (!workspace) return null;
        if (!ws) ws = workspace;
        ring = window.ScimapUi.ring(0, 0);
        const node = h("button.sm-chip-btn.sm-guide-btn", { type: "button", "aria-haspopup": "dialog",
            "data-guide": "header.guide", "data-tooltip": "Guided analysis", "data-tooltip-placement": "bottom",
            onclick: (e) => openBrowser(e.currentTarget) },
        icon("compass"), h("span.sm-chip-name", null, "Guide"), ring.node);
        paintHeader(node);
        return node;
    }

    /** The Guide button at the foot of the plot sidebar (the one way into the
     *  guide browser). `compact` draws the icon and the ring only. */
    function footButton(workspace, compact) {
        if (!workspace) return null;
        if (!ws) ws = workspace;
        ring = window.ScimapUi.ring(0, 0);
        const node = h("button.sm-insp-guide.sm-guide-btn" + (compact ? ".is-compact" : ""), { type: "button", "aria-haspopup": "dialog",
            "aria-label": "Guided analysis", "data-guide": "header.guide", "data-tooltip": "Guided analysis",
            onclick: (e) => openBrowser(e.currentTarget) },
        icon("compass", "sm"), compact ? null : h("span", null, "Guide"), ring.node);
        paintHeader(node);
        return node;
    }

    function paintHeader(node) {
        const btn = node || (live() && ws.root.querySelector(".sm-guide-btn"));
        if (!btn || !ring) return;
        const s = core() && core().session ? core().session() : null;
        const p = s && s.progress ? s.progress : null;
        const show = Boolean(progress && progress.active && p && p.total);
        ring.node.hidden = !show;
        if (show) ring.set(p.done, p.total);
        btn.classList.toggle("is-active", Boolean(progress && progress.active));
    }

    function start(guideId, options) {
        const g = core();
        if (!g || !live()) return;
        if (window.ScimapUi.isOpen && window.ScimapUi.isOpen()) window.ScimapUi.close();
        g.start(PROVIDER, ws.notebookId, guideId, options || {});
    }

    function recommended() {
        const list = (catalog && catalog.guides) || [];
        return list.find((x) => x.recommended) || list[0] || null;
    }

    /** One line in an empty notebook: the way into a guide, never a guide opened on its own. */
    function offerRow(workspace) {
        if (!workspace || (progress && progress.active)) return null;
        const g = recommended();
        if (!g) return null;
        return h("div.sm-guide-offer", null, icon("compass"),
            h("div.sm-guide-offer-text", null, h("strong", null, g.title),
                h("span", null, "A guided analysis of this data, step by step: why each step, how to set it, and what to look for.")),
            button("Start the guide", { kind: "quiet", onclick: () => start(g.id, {}) }));
    }

    function openBrowser(anchor) {
        const g = core();
        const body = h("div.sm-guide-browser", { role: "dialog", "aria-label": "Guided analysis" });
        const entry = activeEntry();
        const s = g && g.session ? g.session() : null;
        if (progress && progress.active && entry) {
            const hidden = Boolean(progress.hidden || (s && s.hidden));
            body.append(h("div.sm-guide-resume", null,
                h("div.sm-guide-resume-head", null, h("span.sm-guide-kicker", null, hidden ? "Paused" : "In progress"),
                    h("strong", null, guideTitle(progress.active))),
                s && s.stepInfo ? h("span.sm-guide-where", null, s.stepInfo.title) : null,
                h("div.sm-guide-actions", null,
                    button(hidden ? "Resume" : "Show the card", { kind: "primary", onclick: () => { window.ScimapUi.close(); g.show(); } }),
                    button("Restart", { kind: "quiet", onclick: () => { window.ScimapUi.close(); g.restart(); } }),
                    button("End", { kind: "quiet", onclick: () => { window.ScimapUi.close(); g.exit(); } }))));
            const outline = s && s.outline ? s.outline : null;
            if (outline && outline.length) {
                body.append(h("div.sm-guide-label", null, "Stages"));
                body.append(h("ol.sm-guide-outline", null, outline.map((st) => h("li", null,
                    h("button.sm-guide-stage.is-" + (st.status || "available"), { type: "button",
                        disabled: st.status === "blocked" || null,
                        title: st.status === "blocked" ? st.reason || null : (st.outdated ? st.outdated_reason || null : null),
                        onclick: () => { window.ScimapUi.close(); g.show(); g.goto({ stage: st.id }); } },
                    h("span.sm-guide-mark"), h("span.sm-guide-stage-name", null, st.title),
                    st.steps && st.steps.total ? h("span.sm-guide-count", null, st.steps.done + "/" + st.steps.total) : null)))));
            }
        }
        const list = (catalog && catalog.guides) || [];
        if (list.length) {
            body.append(h("div.sm-guide-label", null, progress && progress.active ? "Other guides" : "Guides for this data"));
            list.filter((x) => !progress || x.id !== progress.active)
                .sort((a, b) => Number(Boolean(b.recommended)) - Number(Boolean(a.recommended))).forEach((x) => body.append(
                h("button.sm-guide-item", { type: "button", onclick: () => start(x.id, {}) },
                    h("span.sm-guide-item-head", null, h("strong", null, x.title),
                        x.recommended ? h("span.sm-tag", null, "Suggested") : null,
                        x.resume && x.resume.done ? h("span.sm-guide-count", null, x.resume.done + "/" + x.resume.total) : null),
                    h("span.sm-guide-item-sub", null, x.summary || ""))));
        }
        const tools = (catalog && catalog.tools) || {};
        const ids = Object.keys(tools).filter((id) => ws.tools && ws.tools[id] && !(ws.view.availability[id] || {}).hidden);
        if (ids.length) {
            body.append(h("div.sm-guide-label", null, "One step at a time"));
            body.append(h("div.sm-guide-tools", null, ids.map((id) => h("button.sm-guide-tool", { type: "button",
                onclick: () => start(tools[id].guide, {}) }, icon(ws.tools[id].icon || "info", "sm"), ws.tools[id].name))));
        }
        if (!list.length && !ids.length) body.append(h("p.sm-guide-empty", null, "No guide fits this data yet."));
        const auto = window.ScimapUi.toggle({ label: "Offer the guide in new notebooks", on: true,
            onChange: (on) => g && g.prefs && g.prefs.set({ auto: on }) });
        if (g && g.prefs) g.prefs.get().then((p) => auto.set(p && p.auto !== false)).catch(() => null);
        body.append(h("label.sm-guide-auto", null, auto.node, h("span", null, "Offer the guide in new notebooks")));
        window.ScimapUi.float(anchor, body, { align: "end", width: 340 });
    }

    // -- life with the page ------------------------------------------------------

    function view(workspace, value) {
        if (!workspace) return;
        lastView = value;
        if (workspace !== ws) return;
        if (value && value.guide && value.guide.state && core()) core().push(PROVIDER, ws.notebookId, value.guide.state);
        if (value && value.guide && progress) {
            if (progress.active !== value.guide.active || progress.hidden !== value.guide.hidden) refreshCatalog();
        }
    }

    function attach(workspace) {
        ws = workspace;
        const g = core();
        if (!g) return;
        if (unhost) unhost();
        unhost = g.host(HOST, {
            active: () => live(),
            mount: () => ws.root,
            root: () => ws.root,
            resolve, reveal, obstacles, insets, travel,
            pillMount: () => (live() ? ws.root.querySelector(".sm-side-foot") : null),
            z: 1150,
        });
        if (!ws._guideListening) {
            ws._guideListening = true;
            g.on("change", () => paintHeader());
        }
        refreshCatalog(true).then(() => {
            if (!live()) return;
            if (lastView && lastView.guide && lastView.guide.state) g.push(PROVIDER, ws.notebookId, lastView.guide.state);
            const s = g.session ? g.session() : null;
            const here = s && s.provider === PROVIDER && s.ref === ws.notebookId;
            if (here) g.resume();
            // Reopened (or Plexora restarted): carry on where it was, hidden if it was hidden.
            else if (progress && progress.active) g.resume(PROVIDER, ws.notebookId, progress.active);
            if (ws.view && ws.paintColumn) ws.paintColumn();
        });
    }

    function detach(workspace) {
        if (workspace !== ws) return;
        if (core()) core().flush();
        if (unhost) { unhost(); unhost = null; }
        ws = null;
    }

    function has(tool) {
        return Boolean(catalog && catalog.tools && catalog.tools[tool]);
    }

    function forCell(cell) {
        if (!has(cell.tool)) return;
        start(catalog.tools[cell.tool].guide, { cell: cell.id });
    }

    // -- a tool's compass: its video, at the part about it ------------------------

    // A tool whose video is another plugin's: gating in the viewer is the Thresholding tool.
    const PARTS = { gating: "gating.thresholding" };
    // What is not a tool, or goes by another name on screen.
    const NAMED = {
        notebook: { title: "Single-cell analysis", purpose: "Add steps, run them, and read their plots." },
        data: { title: "View data", purpose: "See the cells, labels, markers and tissue in the data you have open." },
        regions: { title: "ROIs" },
        subset: { title: "Subsets" },
    };
    const partOf = (name) => PARTS[name] || PROVIDER + "." + name;

    /** Whether a video covers this tool (or "notebook", "data"): known at render, so no request. */
    function covered(name) {
        const t = window.PlexoraTutorials;
        return Boolean(t && t.part && t.part(partOf(name)));
    }

    /** The guide card of `name`: its part of the video, what the tool does, and Show me how where the
     *  notebook has a guide for it. `cell`: the step it was asked from. `before`: what steps aside for the
     *  guide (a sheet, the library). */
    function openTool(workspace, name, options) {
        const o = options || {};
        if (!ws) ws = workspace;
        const tool = (workspace.tools || {})[name] || {};
        const said = NAMED[name] || {};
        const flow = window.ScimapWorkflow;
        const stage = o.stage || (o.cell && flow && flow.stageOf ? flow.stageOf(workspace, o.cell) : null);
        const intro = (stage && stage.intro) || {};
        // A step of the guided analysis may have a part of its own (Name the neighborhoods, a Name groups step).
        const at = stage && covered(stage.id) ? stage.id : name;
        // A view with a row of its own (Cell density) is walked through as the step it opens.
        const guided = has(name) ? name : tool.opens;
        let go = null;
        if (name === "notebook") {
            const g = recommended();
            if (g && !(progress && progress.active)) go = () => start(g.id, {});
        } else if (guided && has(guided)) {
            go = () => (o.cell ? forCell(o.cell) : start(catalog.tools[guided].guide, {}));
        }
        return window.PlexoraTutorials.openPart(partOf(at), {
            title: o.title || said.title || tool.name, purpose: said.purpose || intro.what || tool.summary,
            notes: [intro.why, intro.how].filter(Boolean),
            onStart: go && (() => { if (o.before) o.before(); go(); }),
        });
    }

    /** The compass beside a tool's name, or null when no video covers it. A button of its own, never inside
     *  the tool's: it opens the card and adds nothing. */
    function compass(workspace, name, options) {
        if (!covered(name)) return null;
        const title = (options && options.title) || (NAMED[name] || {}).title || ((workspace.tools || {})[name] || {}).name || "";
        return h("button.sm-compass.plx-guide-icon", { type: "button", "aria-label": "Guide to " + title,
            "aria-haspopup": "dialog", "data-tooltip": "Guide",
            onclick: (e) => { e.stopPropagation(); openTool(workspace, name, options); } }, icon("compass"));
    }

    return { view, attach, detach, headerButton, footButton, offerRow, has, forCell, resolve, covered, openTool, compass, ANCHORS };
})();
