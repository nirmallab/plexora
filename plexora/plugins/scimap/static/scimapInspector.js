// The plot sidebar: the controls of the plot that is selected.
//
// It follows the selection (Customize on a plot's bar, then a click on any
// plot). Visualization is always open: a card per view, each a small drawing
// of what it plots. Below it, Data, Display and Export (Annotate too on a
// UMAP) fold as an accordion, one open at a time, and the open one is
// remembered. A row is a label and its control on one line, stacked when the
// sidebar is too narrow. The foot keeps Reset view, Copy the call and Figure
// Builder in reach.
//
// Nothing here runs a step: every control redraws the plot from what its run
// stored (scimapViews.js owns that state; this reads and writes it). The
// sidebar is rebuilt only when another plot or view is chosen; a change of a
// setting updates its controls in place, so nothing flickers and a thumb
// slides instead of jumping.
//
// Open by default (owner D2) from 1180 px wide, and it follows the step in
// view as the notebook scrolls (scimapFollow.js has the rules): that step's
// plot; for a step that has not run, what it does, its settings in short and
// Run (BEGINNER-R4-14); with no step in view, the notebook summary (its data,
// what needs attention, what was found so far, the next step). A click on a
// plot pins it (the "Pinned" chip lets go). A change of what it shows
// crossfades. A view card replaces the plot it controls; it never adds
// one. How to read this (C7) is a section here, beside the plot, never over
// it (PR-7, BEGINNER-R4-13). Customize, the header button or "]" open it
// again once closed. Under 1180 px wide it opens over the steps as a sheet
// (scimapWorkspace.js lays it out). Its edge drags to resize it.
window.ScimapInspector = (function () {
    "use strict";

    const { h, icon } = window.ScimapDom;
    const V = () => window.ScimapViews;
    const U = () => window.ScimapUi;
    const OPEN_KEY = "plexora.scimap.inspector.open";
    const WIDTH_KEY = "plexora.scimap.inspector.width";
    // Figure Builder's right column: 340 wide, 304 to 520 by its edge.
    const MIN_W = 304;
    const MAX_W = 520;
    const WIDTH = 340;
    //: Steps needing attention listed before Show more.
    const DUE_MAX = 5;
    // C1: the step-state words are scimapKit.js's one table.
    const stateWord = (cell) => window.ScimapKit.stateWord(cell.state, cell);

    /** A done step in view with no plot drawn: a tool whose result has views (`tool.plots`, server
     *  tools.describe) draws them when the step is open; only a tool without any has "no plots". */
    function doneNote(tool, cell) {
        if (!tool || !tool.plots) return null;  // what comes next is shown in their place
        return cell.collapsed ? "Its plots show here when the step is open." : "Its plots show here once they are drawn.";
    }

    // Card names short enough for a card; the tooltip holds the full one.
    const SHORT = { grouped: "By sample column", where: "Where each is", binary: "More or less", similarity: "Similarity",
        correlation: "Correlation", holds: "Composition", radii: "Across radii", voronoi: "Voronoi", related: "Related" };

    function readWidth() {
        try {
            const v = Number(window.localStorage.getItem(WIDTH_KEY));
            if (v >= MIN_W && v <= MAX_W) return v;
        } catch (_) { /* private window */ }
        return WIDTH;
    }

    function tipText(view, i) {
        return view.name + (view.hint ? " — " + view.hint : "") + (i < 4 ? "  ·  key " + (i + 1) : "");
    }

    function set(opts) {
        return Object.keys(opts || {}).filter((k) => opts[k] !== null && opts[k] !== undefined);
    }

    class Inspector {
        constructor(ctx) {
            this.ctx = ctx;
            this.acc = new (U().Accordion)({ storeKey: OPEN_KEY, initial: "data", fallback: "data", folded: "read",
                onChange: (id) => { if (id === "read") this.ctx.helpOpened?.(); } });
            this.root = h("aside.sm-inspector", { "aria-label": "Plot settings" });
            this.setWidth(readWidth());
            this.grip = h("div.sm-insp-grip", { role: "separator", "aria-orientation": "vertical", "aria-label": "Resize the sidebar" });
            this.wireGrip();
            this.updaters = [];
            this.panelKey = null;
            this.viewKey = null;
            // What it shows with no plot chosen: the notebook summary or a step (scimapFollow.js sets it).
            this.target = { kind: "summary" };
            this.pinned = null;
            this.shownId = null;
            this.pinHost = h("span.sm-insp-pinhost");
            this.unwatch = V().watch(() => this.paint());
            this.onSelected = () => requestAnimationFrame(() => this.paintCount());
            window.addEventListener("plexora:cells-selected", this.onSelected);
            this.paint();
        }

        destroy() {
            this.dropGhost();
            window.removeEventListener("plexora:cells-selected", this.onSelected);
            if (this.unwatch) this.unwatch();
            U().close();
            this.detachAnnotate();
            this.root.remove();
        }

        // -- width ---------------------------------------------------------------

        setWidth(w) {
            this.width = Math.round(Math.max(MIN_W, Math.min(MAX_W, w)));
            this.root.style.setProperty("--sm-insp-w", this.width + "px");
        }

        wireGrip() {
            let start = null;
            const end = () => {
                if (!start) return;
                start = null;
                this.root.classList.remove("is-resizing");
                try { window.localStorage.setItem(WIDTH_KEY, String(this.width)); } catch (_) { /* private window */ }
                if (this.ctx.reflow) this.ctx.reflow();
            };
            this.grip.addEventListener("pointerdown", (e) => {
                if (e.button !== 0) return;
                e.preventDefault();
                start = { x: e.clientX, w: this.width };
                try { this.grip.setPointerCapture(e.pointerId); } catch (_) { /* a synthetic event */ }
                this.root.classList.add("is-resizing");
            });
            this.grip.addEventListener("pointermove", (e) => {
                if (start) this.setWidth(Math.min(start.w + (start.x - e.clientX), window.innerWidth * 0.6));
            });
            this.grip.addEventListener("pointerup", end);
            this.grip.addEventListener("lostpointercapture", end);
            this.grip.addEventListener("dblclick", () => {
                this.setWidth(WIDTH);
                start = { x: 0, w: WIDTH };
                end();
            });
        }

        // -- painting ------------------------------------------------------------

        paint() {
            const cur = V().current();
            const id = cur ? "plot:" + cur.s.cell.id + "/" + cur.p.id
                : this.target.kind === "step" ? "step:" + this.target.id : "summary";
            const cellOf = (key) => (key && key.indexOf("plot:") === 0 ? key.slice(5).split("/")[0] : key && key.slice(5));
            // Another plot, step or the summary: the old content fades out over the new.
            const fade = this.shownId !== null && id !== this.shownId;
            const sameStep = fade && cellOf(id) === cellOf(this.shownId);
            this.shownId = id;
            if (!cur) {
                this.panelKey = this.viewKey = null;
                this.swap(fade, () => this.paintEmpty());
                return;
            }
            const panelKey = cur.s.cell.id + "/" + cur.p.id + "/" + cur.s.runId;
            const viewKey = panelKey + "/" + cur.p.view;
            if (viewKey !== this.viewKey) this.acc.fold();
            if (panelKey !== this.panelKey) {
                this.panelKey = panelKey;
                this.viewKey = viewKey;
                this.swap(fade, () => this.build(cur, fade && !sameStep));
            } else if (viewKey !== this.viewKey) {
                this.viewKey = viewKey;
                this.markCards(cur);
                this.paintSections(cur);
                this.paintFoot(cur);
            } else if (cur.view.kind === "embedding" && this.embedOf(cur) !== this.shownEmbed) {
                // The plot's scatter was drawn (or replaced) after these sections: they take its controls.
                this.paintSections(cur);
                this.paintFoot(cur);
            } else {
                this.updaters.forEach((fn) => { try { fn(cur); } catch (_) { /* one control's own problem */ } });
                this.paintFoot(cur);
            }
        }

        // -- the crossfade --------------------------------------------------------

        /** `render` draws the new content; with `fade`, the old content lies over it and fades out. */
        swap(fade, render) {
            this.dropGhost();
            const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
            if (!fade || reduce || !this.root.isConnected || !this.body) {
                render();
                return;
            }
            const ghost = h("div.sm-insp-ghost", { "aria-hidden": "true", inert: "" });
            const oldBody = this.body;
            const scrolled = oldBody.scrollTop;
            Array.from(this.root.childNodes).forEach((n) => { if (n !== this.grip) ghost.append(n); });
            render();
            this.root.append(ghost);
            if (scrolled && oldBody.isConnected) oldBody.scrollTop = scrolled;
            this.ghost = ghost;
            requestAnimationFrame(() => requestAnimationFrame(() => { if (this.ghost === ghost) ghost.classList.add("is-out"); }));
            this.ghostTimer = setTimeout(() => { if (this.ghost === ghost) this.dropGhost(); }, 320);
        }

        dropGhost() {
            clearTimeout(this.ghostTimer);
            if (this.ghost) this.ghost.remove();
            this.ghost = null;
        }

        // -- pinned ---------------------------------------------------------------

        /** The "Pinned" chip in the head while a click holds the sidebar on a plot. */
        setPinned(pin) {
            this.pinned = pin || null;
            this.pinHost.textContent = "";
            const cur = V().current();
            if (!pin || !cur || cur.s.cell.id !== pin.cell) return;
            this.pinHost.append(h("button.sm-insp-pin", { type: "button", "aria-label": "Unpin: follow the step in view",
                "data-tooltip": "Follow the step in view  Esc", "data-tooltip-placement": "bottom",
                onclick: () => { if (this.ctx.unpin) this.ctx.unpin(); } },
            h("span", null, "Pinned"), icon("x", "xs")));
        }

        // -- no plot chosen ---------------------------------------------------------

        paintEmpty() {
            this.detachAnnotate();
            const nb = (this.ctx.notebook && this.ctx.notebook()) || { cells: [], title: "Notebook" };
            const step = this.target.kind === "step" ? nb.cells.find((c) => c.id === this.target.id) : null;
            // The followed step has plots now (it has just run): show them (C6).
            const first = step ? V().firstPanel(step.id) : null;
            if (first) {
                V().select(step.id, first);
                return;
            }
            if (step && !(this.ctx.moved && this.ctx.moved())) this.paintStep(step);
            else this.paintSummary(nb);
        }

        frame(titles, body, foot) {
            const named = h("div.sm-insp-titles", null, titles);
            // The same panel drawn again (every poll while a step runs): the one on the page stays, so its body is
            // never rebuilt and its scrollbar never flashes (owner 2026-12-16).
            const said = [named.outerHTML, this.pinHost.innerHTML, body ? body.outerHTML : "", foot ? foot.outerHTML : ""].join("\u0000");
            if (said === this.framed && this.frameBody && this.frameBody.isConnected && this.root.contains(this.frameBody)) {
                if (this.body === body) this.body = this.frameBody;
                return;
            }
            this.framed = said;
            this.frameBody = body;
            this.root.textContent = "";
            this.root.append(this.grip, h("div.sm-insp-head", null, named, this.pinHost, this.closeButton()), body, foot);
        }

        // The notebook at a glance: its data, what needs attention, what was found, what is next.
        paintSummary(nb) {
            const keep = this.body && this.body.classList.contains("is-notebook") ? this.body.scrollTop : 0;
            this.pinHost.textContent = "";
            const sum = window.ScimapFollow.summary(this.ctx);
            const moved = this.ctx.moved ? this.ctx.moved() : null;
            const sections = (moved ? [this.dataSummary(sum.data), this.changedSection(moved), this.attentionSection(sum.attention)]
                : [this.dataSummary(sum.data), this.attentionSection(sum.attention),
                    this.foundSection(sum.found), this.nextSection(sum.next)]).filter(Boolean);
            this.body = h("div.sm-insp-body.is-notebook", null, sections);
            // Save data is the top bar's and Run all the title's (one place each); the Guide lives here.
            const foot = h("div.sm-insp-foot", null,
                h("span.sm-spacer"),
                this.ctx.guideButton ? this.ctx.guideButton(false) : null);
            this.frame([h("span.sm-insp-eyebrow", null, "Notebook"), h("strong", null, nb.title || "Notebook")], this.body, foot);
            this.body.scrollTop = keep;
        }

        sumSection(id, title, content, sub) {
            return h("section.sm-insp-sum", { "data-section": id },
                h("div.sm-insp-sum-head", null, h("span.sm-ui-acc-title", null, title), sub ? h("span.sm-insp-sum-sub", null, sub) : null),
                content);
        }

        // The data new steps start on (the top bar's picker, the same menu), and its size.
        dataSummary(d) {
            const F = window.ScimapFormat;
            if (!d.exists) return this.sumSection("data", "Data", h("p.sm-insp-quiet", null, "Not prepared yet"));
            const entry = d.entry;
            const name = entry ? entry.name : "All cells";
            const pick = h("button.sm-insp-datapick", { type: "button", "aria-haspopup": "dialog", "aria-label": "Data: " + name,
                "data-tooltip": this.ctx.dataTip ? this.ctx.dataTip() : null,
                onclick: (e) => this.ctx.pickData && this.ctx.pickData(e.currentTarget) },
            icon(entry && entry.kind !== "main" ? "filter" : "database", "sm"), h("span.sm-insp-datapick-name", null, name),
            icon("chevD", "xs"));
            const type = this.ctx.dataType ? this.ctx.dataType() : {};
            const feature = /^st-/.test(String(type.mode || "")) || type.raw_counts ? "gene" : "marker";
            const stat = (value, word, exact) => h("div.sm-insp-stat", { "data-tooltip": exact || null },
                h("strong", null, value), h("span", null, word));
            const stats = h("div.sm-insp-stats", null,
                stat(F.count(d.cells || 0), "cells", d.cells >= 10000 ? F.exact(d.cells) + " cells" : null),
                stat(String(d.images), d.images === 1 ? "image" : "images"),
                stat(String(d.markers), feature + (d.markers === 1 ? "" : "s")));
            return this.sumSection("data", "Data", [pick, stats]);
        }

        stepRow(item, right, onclick) {
            const tool = this.ctx.tools[item.tool] || {};
            return h("button.sm-insp-row" + (item.tone ? ".is-" + item.tone : ""), { type: "button", onclick },
                h("span.sm-insp-row-num", null, String(item.index).padStart(2, "0")),
                icon(item.icon || tool.icon || "grid", "sm"),
                h("span.sm-insp-row-name", null, item.name),
                right);
        }

        attentionSection(items) {
            if (!items.length) return null;
            const go = (id) => (this.ctx.goStep ? this.ctx.goStep(id) : null);
            const stale = items.filter((it) => it.why === "Out of date").length;
            const shown = this.allDue || items.length <= DUE_MAX + 1 ? items : items.slice(0, DUE_MAX);
            const update = stale > 1 && this.ctx.ws ? h("button.sm-btn-link", { type: "button",
                "data-tooltip": "Runs the steps that are out of date, in order",
                onclick: () => this.ctx.ws.runAll(false, true) }, "Update all " + stale) : null;
            return this.sumSection("attention", "Needs attention", h("div.sm-insp-rows", null, shown.map((it) =>
                this.stepRow(it, h("span.sm-insp-row-why", null, h("span.sm-insp-row-dot", { "aria-hidden": "true" }), it.why),
                    () => go(it.id))), shown.length < items.length ? h("button.sm-btn-link.sm-insp-more", { type: "button",
                onclick: () => { this.allDue = true; this.paint(); } }, "Show " + (items.length - shown.length) + " more") : null), update);
        }

        foundSection(items) {
            // What the notebook's hypotheses came to leads: each says how it stands and opens its page.
            const claims = this.ctx.claims ? this.ctx.claims() : [];
            // A step a hypothesis was settled by is said once, by the hypothesis.
            const told = new Set(claims.flatMap((c) => c.cells || []));
            items = items.filter((it) => !told.has(it.cell));
            if (!items.length && !claims.length) return null;
            const go = (id) => (this.ctx.goStep ? this.ctx.goStep(id) : null);
            return this.sumSection("found", "Found so far", h("ul.sm-insp-found", null, claims.map((c) => h("li", null, h("p.sm-insp-found-text", null, c.text),
                h("button.sm-insp-found-step", { type: "button", onclick: c.go }, h("span", null, c.word), icon("chevR", "xs")))), items.map((it) =>
                h("li", null, h("p.sm-insp-found-text", { "data-tooltip": it.full || (it.text.length > 110 ? it.text : null) }, it.text),
                    h("button.sm-insp-found-step", { type: "button", "aria-label": "Go to step " + it.index + ": " + it.name,
                        onclick: () => go(it.cell) }, h("span", null, String(it.index).padStart(2, "0") + " " + it.name),
                    icon("chevR", "xs"))))));
        }

        /** What moved in the notebook's research, newest first (scimapQuestions.js). */
        changedSection(rows) {
            return this.sumSection("changed", "What changed", rows.length ? h("ul.sm-insp-found.is-changed", null, rows.map((r) => h("li", null,
                h(r.go ? "button.sm-insp-changed" : "div.sm-insp-changed", { "data-tooltip": r.detail || null, ...(r.go ? { type: "button", onclick: r.go } : {}) },
                    // What the line is, before its words: an idea is not read as something found.
                    r.mark && r.mark.word ? h("span.sm-q-badge" + (r.mark.tone && r.mark.tone !== "plain" ? ".is-" + r.mark.tone : ""), null, r.mark.word) : null,
                    h("span.sm-insp-changed-text", null, r.text))))) : h("p.sm-insp-quiet", null, "Nothing yet"));
        }

        nextSection(next) {
            if (!next) return null;
            const go = () => (this.ctx.goNext ? this.ctx.goNext(next) : null);
            return this.sumSection("next", "Next", h("button.sm-insp-next", { type: "button", onclick: go,
                "data-tooltip": next.why && next.why.length > 60 ? next.why : null },
            icon(next.kind === "stage" ? "compass" : (next.icon || "plus"), "sm"),
            h("span.sm-insp-next-text", null, h("strong", null, next.label), next.why ? h("span", null, next.why) : null),
            icon("chevR", "xs")));
        }

        // A step in view that has no plot: its state, what it does, its settings in short, and its one action.
        paintStep(cell) {
            this.pinHost.textContent = "";
            const tool = window.ScimapFunction.toolOf(cell, this.ctx.tools);
            this.body = h("div.sm-insp-body.is-step", null, this.stepCard(cell));
            const foot = h("div.sm-insp-foot", null,
                this.ctx.guideButton ? this.ctx.guideButton(true) : null,
                h("span.sm-spacer"),
                this.openStepButton(cell),
                this.stepAction(cell));
            this.frame([h("span.sm-insp-eyebrow", null, "Step " + String(this.ctx.index(cell.id)).padStart(2, "0")),
                h("strong", null, tool.name)], this.body, foot);
        }

        // The state's one action (scimapKit.js STATES): Run, Retry, Run again, Stop; a choice in the step is gone to.
        stepAction(cell) {
            const kit = window.ScimapKit;
            const state = kit.stateOf(cell.state, cell);
            const word = kit.STATES[state].action;
            if (!word || cell.tool === "gate") return null;
            // An open step has its own Run, the one main button in view.
            if (!cell.collapsed && (state === "idle" || state === "cancelled")) return null;
            const busy = state === "running" || state === "queued";
            // Something still to choose (Proximity score's cell types): gone to, never run into a refusal.
            const inStep = state === "needs_fixing" || (!busy && window.ScimapCells.needs(cell,
                { tools: this.ctx.tools, work: (this.ctx.working ? this.ctx.working() : this.ctx.work) || {} })) || (cell.derived && cell.derived.switch && cell.state === "outdated");
            const label = inStep ? "Go to step" : word;
            const onclick = () => {
                if (busy) this.ctx.cancel(cell.id);
                else if (inStep) this.ctx.goStep(cell.id);
                else this.ctx.run(cell.id);
            };
            return h("button.sm-insp-fb.sm-insp-run", { type: "button", onclick },
                icon(busy ? "stop" : inStep ? "arrowR" : state === "idle" || state === "cancelled" ? "play" : "refresh", "sm"),
                h("span", null, label));
        }

        stepCard(cell) {
            const tool = window.ScimapFunction.toolOf(cell, this.ctx.tools);
            const running = cell.state === "running" || cell.state === "queued";
            const rows = window.ScimapFollow.settings(tool, (cell.function ? (cell.params || {}).arguments : cell.params) || {},
                (this.ctx.working ? this.ctx.working() : this.ctx.work) || {}, cell)
                .map(([k, v]) => this.row(k, h("span.sm-insp-fact", { "data-tooltip": v.length > 26 ? v : null }, v)));
            // An open step that has not run shows its settings itself, right beside: not twice.
            const beside = !cell.collapsed && !cell.run;
            // The Gate step never "runs": its gates are drawn in the step, so it has no state word or note here.
            const gate = cell.tool === "gate";
            return h("div.sm-insp-stepcard", null,
                gate ? null : h("div.sm-insp-stepcard-state", null,
                    h("span.sm-insp-step-state.is-" + window.ScimapFollow.railState(cell), { "aria-hidden": "true" }),
                    h("span", null, stateWord(cell))),
                tool.summary ? h("p", null, tool.summary) : null,
                rows.length && !beside ? h("div.sm-insp-settings", null, rows) : null,
                gate || (cell.state === "done" && !doneNote(tool, cell)) ? null
                    : h("p.sm-insp-stepcard-note", null, running ? "Its views show here when it finishes."
                        : cell.state === "done" ? doneNote(tool, cell)
                            : "Its views show here once it has run."));
        }

        /** A done step whose plots are not drawn: folded, its plots show here once it is open (a UMAP folded by
         *  Collapse all said "no plots"). `Open step` unfolds it. */
        openStepButton(cell) {
            const tool = this.ctx.tools[cell.tool] || {};
            if (cell.state !== "done" || !cell.collapsed || !tool.plots || !this.ctx.openStep) return null;
            return h("button.sm-insp-fb", { type: "button", onclick: () => this.ctx.openStep(cell.id) },
                icon("expand", "sm"), h("span", null, "Open step"));
        }

        closeButton() {
            return h("button.sm-insp-icon", { type: "button", "aria-label": "Hide the sidebar", "data-tooltip": "Hide sidebar  ]",
                "data-tooltip-placement": "bottom", "data-tooltip-align": "right", onclick: () => this.ctx.closeInspector() }, icon("panelClose"));
        }

        build(cur, fresh) {
            // Another step's plot starts at the top; another plot of the same step keeps the place.
            const keep = this.body && !fresh ? this.body.scrollTop : 0;
            this.detachAnnotate();
            this.root.textContent = "";
            const tool = window.ScimapFunction.toolOf(cur.s.cell, this.ctx.tools);
            const index = this.ctx.index(cur.s.cell.id);
            const head = h("div.sm-insp-head", null,
                h("div.sm-insp-titles", null, h("span.sm-insp-eyebrow", null, "Step " + String(index).padStart(2, "0")),
                    h("strong", null, tool.name)),
                this.pinHost, this.closeButton());
            this.setPinned(this.pinned);
            this.cards = h("div.sm-insp-cards", { role: "radiogroup", "aria-label": "Visualization" });
            const views = cur.s.catalogue.views || [];
            this.viz = h("section.sm-insp-viz", null,
                h("div.sm-insp-viz-head", null, h("span.sm-ui-acc-title", null, "Visualization"),
                    h("span.sm-insp-viz-n", null, views.length + (views.length === 1 ? " view" : " views"))),
                this.cards);
            this.paintCards(cur);
            this.sectionsHost = h("div.sm-insp-sections");
            this.body = h("div.sm-insp-body", null, this.viz, this.sectionsHost);
            this.footHost = h("div.sm-insp-foot");
            this.footKey = null;
            this.root.append(this.grip, head, this.body, this.footHost);
            this.paintSections(cur);
            this.paintFoot(cur);
            this.body.scrollTop = keep;
        }

        // -- visualization -----------------------------------------------------------

        paintCards(cur) {
            const { s, p } = cur;
            this.cards.textContent = "";
            (s.catalogue.views || []).forEach((v, i) => {
                const kind = v.kind === "image" ? h("span.sm-insp-card-kind", { "aria-label": "Drawn as a picture" }, icon("image", "xs"))
                    : v.kind === "compute" ? h("span.sm-insp-card-kind", { "aria-label": "Computed when first opened" }, icon("radii", "xs")) : null;
                const tip = tipText(v, i) + (v.kind === "image" ? "  ·  a picture" : v.kind === "compute" ? "  ·  computes when opened" : "");
                this.cards.append(h("button.sm-insp-card", { type: "button", role: "radio", "data-view": v.id,
                    "data-tooltip": tip, "aria-label": v.name,
                    onclick: () => {
                        const now = V().current();
                        if (now && v.id !== now.p.view) {
                            V().setView(s.cell.id, p.id, v.id);
                            if (this.ctx.ws && this.ctx.ws.bringUp) this.ctx.ws.bringUp(s.cell.id);   // a plot chosen low on the page drew under the chat box
                        }
                        // A folded step shows no plot: picking one opens the step at it.
                        if (s.cell.collapsed && this.ctx.goStep) this.ctx.goStep(s.cell.id);
                    } },
                U().preview(v), h("span.sm-insp-card-name", null, SHORT[v.id] || v.name),
                kind, h("span.sm-insp-card-check", { "aria-hidden": "true" }, icon("check", "xs"))));
            });
            this.markCards(cur);
        }

        markCards(cur) {
            this.cards.querySelectorAll(".sm-insp-card").forEach((card) => {
                const on = card.dataset.view === cur.p.view;
                card.classList.toggle("is-on", on);
                card.setAttribute("aria-checked", String(on));
            });
        }

        // -- the folding sections ------------------------------------------------------

        paintSections(cur) {
            U().close();
            this.detachAnnotate();
            this.updaters = [];
            this.acc.reset();
            this.sectionsHost.textContent = "";
            const sections = cur.view.kind === "embedding" ? this.embeddingSections(cur) : this.plotSections(cur);
            sections.filter(Boolean).forEach((node) => this.sectionsHost.append(node));
            this.acc.settle();
        }

        section(id, title, rows, sub) {
            const content = (rows || []).flat().filter(Boolean);
            if (!content.length) return null;
            const text = typeof sub === "function" ? sub(V().current()) : sub;
            if (typeof sub === "function") this.updaters.push((now) => this.acc.setSub(id, sub(now)));
            return this.acc.section(id, title, { content, sub: text });
        }

        row(label, control, note) {
            return h("div.sm-ui-row", null,
                h("span.sm-ui-label", null, h("span", null, label),
                    note ? h("span.sm-ui-info", { tabindex: "0", role: "img", "data-tooltip": note, "aria-label": note }, icon("info", "xs")) : null),
                h("div.sm-ui-control", null, control));
        }

        plotSections(cur) {
            const { s, p, view } = cur;
            const data = [];
            const display = [];
            const dataKeys = [];
            const displayKeys = [];
            // A control on the plot (`on_plot`: what it is of, its images, its switches) is set there only.
            const onPlot = new Set(view.on_plot || []);
            (view.controls || []).forEach((key) => {
                if (onPlot.has(key)) return;
                const c = V().control(s, key);
                if (!c) return;
                const made = this.control(s, p, key, c);
                if (!made) return;
                const row = this.row(c.label, made, c.note);
                if (c.section === "data") { data.push(row); if (c.type === "multi") dataKeys.push(key); }
                else { display.push(row); displayKeys.push(key); }
            });
            const text = (now, keys) => (now ? keys.map((k) => this.valueText(now.s, now.p, k, V().control(now.s, k)))
                .filter(Boolean).join(" · ") : "");
            // How to read this stands last, folded until asked for (owner, 2026-12-28).
            return [
                this.section("data", "Data", data, (now) => text(now, dataKeys)),
                this.section("display", "Display", display, (now) => text(now, displayKeys)),
                this.extraSection(cur),
                this.exportSection(cur),
                this.readSection(cur),
            ];
        }

        // What the assistant set on this plot beyond its controls (`opts.extra`: `name = value` lines for its SCIMAP
        // Pro function): shown, and taken off one by one. Nothing set, no section.
        extraSection(cur) {
            const lines = (now) => String((now && now.p.opts.extra) || "").split("\n").filter((l) => l.trim());
            const had = lines(cur).join("\n");
            this.updaters.push((now) => { if (now && now.p.id === cur.p.id && lines(now).join("\n") !== had) this.paintSections(now); });
            if (!had) return null;
            return this.section("extra", "Also set", lines(cur).map((line) => {
                const at = line.indexOf("=");
                const name = line.slice(0, at).trim();
                return h("div.sm-insp-extra", null, h("code", null, name), h("span", { "data-tooltip": line.slice(at + 1).trim() }, line.slice(at + 1).trim()),
                    h("button.sm-insp-icon", { type: "button", "aria-label": "Take off " + name, "data-tooltip": "Take off",
                        onclick: () => {
                            const now = V().current() || cur;
                            V().setOpt(now.s.cell.id, now.p.id, "extra", lines(now).filter((l) => l !== line).join("\n") || null);
                        } }, icon("x", "xs")));
            }), String(lines(cur).length));
        }

        // How to read this (C7): the chosen view's reading help, in the
        // sidebar beside the plot (PR-7, BEGINNER-R4-13).
        readSection(cur) {
            const help = cur.view && cur.view.how_to_read;
            if (!window.ScimapReading) return null;
            // WP19: "In your result" first, read from the drawn view; it follows
            // the view, image and top-N choice (the drawn entry carries it).
            const yours = h("div.sm-read-yours");
            let shownKey = null;
            const fill = (now) => {
                if (!now || !V().entryOf) return;
                const key = V().drawnKey(now.s, now.p);
                if (key === shownKey) return;
                shownKey = key;
                V().entryOf(now.s, now.p).then((entry) => {
                    if (shownKey !== key) return;
                    yours.textContent = "";
                    const made = window.ScimapReading.inResult(entry && entry.in_result, {
                        focus: (target) => V().focus(now.s.cell.id, now.p.id, target),
                        clear: () => V().focus(now.s.cell.id, now.p.id, null),
                    });
                    if (made) yours.append(made);
                    // A clustering's stability check, once it ran, in the same plain words.
                    const tool = now.s.cell.tool;
                    if ((tool === "cluster" || tool === "neighborhoods") && this.ctx.stability) {
                        this.ctx.stability(now.s.cell.id, false).then((found) => {
                            const more = shownKey === key && found && window.ScimapReading.inResult(found.in_result, null,
                                "Stability check");
                            if (more) yours.append(more);
                        }).catch(() => {});
                    }
                }).catch(() => { /* the plot says why */ });
            };
            fill(cur);
            this.updaters.push((now) => fill(now));
            return this.section("read", "How to read this", [yours, help ? window.ScimapReading.panel(help) : null]);
        }

        valueText(s, p, key, c) {
            const v = V().effective(s, p, key);
            // A setting that only counts with another one on (the p cut, with Significant only).
            if (c.requires && !V().effective(s, p, c.requires)) return "";
            if (c.type === "segment") return ((c.choices || []).find((x) => x.value === v) || {}).label || "";
            if (c.type === "pair") return V().pairSides(s, p, key).join(" and ");
            if (c.type === "bins") return window.ScimapBins.text(c, (k) => V().effective(s, p, k));
            if (c.type === "toggle") return v && !c.disabled ? c.label : "";
            if (c.type === "range") {
                // As many decimals as the step has: a p cut of 0.05 reads 0.050, not 0.1; 20 cells read 20.
                const step = String(c.step || 1);
                const places = step.includes(".") ? step.split(".")[1].length : 0;
                return (c.prefix || "") + Number(v).toFixed(Number.isInteger(Number(v)) ? places : Math.max(1, places)) + (c.unit || "");
            }
            if (c.type === "multi") return V().multiText(c, V().valueOf(s, p, key));
            return V().choiceLabel(c, v);
        }

        fieldText(c, value) {
            const all = c.choices.length;
            if (!value || !value.length || value.length === all) return { text: all === 1 ? "All" : "All " + all + " " + (c.noun || ""), n: 0 };
            return { text: value.join(", "), n: value.length };
        }

        control(s, p, key, c) {
            const cell = s.cell.id;
            const put = (value) => V().setOpt(cell, p.id, key, value);
            const live = () => V().current() || { s, p };
            if (c.type === "multi") {
                if (!(c.choices || []).length) return null;
                // `defaulted` (Related clusters' Markers): nothing chosen is the view's default set, not every
                // choice, so picking every marker keeps every marker, and a link goes back to the default.
                const f = U().field({ label: c.label, onOpen: (anchor) => {
                    const now = live();
                    U().pickList(anchor, { title: c.label, noun: c.noun || "values", items: c.choices, multiple: true,
                        value: V().valueOf(now.s, now.p, key),
                        onChange: (values, every) => put(every && !c.defaulted ? null : values) });
                } });
                const back = c.defaulted ? h("button.sm-btn-link", { type: "button", hidden: true,
                    onclick: () => put(null) }, "Back to the default markers") : null;
                const update = (now) => {
                    const chosen = now.p.opts[key] !== undefined;
                    const t = c.defaulted && !chosen
                        ? { text: ((V().valueOf(now.s, now.p, key) || []).length
                            ? "Default · " + V().valueOf(now.s, now.p, key).length + " " + (c.noun || "") : "Default"), n: 0 }
                        : this.fieldText(c, V().valueOf(now.s, now.p, key));
                    f.set(t.text, t.n);
                    if (back) back.hidden = !chosen;
                };
                update(live());
                this.updaters.push(update);
                return back ? h("div.sm-stack", null, f.node, back) : f.node;
            }
            if (c.type === "one") {
                if (!(c.choices || []).length) return null;
                const f = U().field({ label: c.label, onOpen: (anchor) => {
                    const now = live();
                    U().pickList(anchor, { title: c.label, noun: c.noun || "values",
                        items: c.choices.map((v) => ({ value: v, label: V().choiceLabel(c, v) })),
                        value: V().effective(now.s, now.p, key), onChange: (v) => put(v === "" && !V().NOTHING.has(key) ? null : v) });
                } });
                const update = (now) => f.set(V().choiceLabel(c, V().effective(now.s, now.p, key)));
                update(live());
                this.updaters.push(update);
                return f.node;
            }
            if (c.type === "pair") {
                if (!(c.choices || []).length) return null;
                const sides = ["a", "b"].map((side, i) => {
                    const f = U().field({ label: "Cell type " + side.toUpperCase(), onOpen: (anchor) => {
                        const now = live();
                        V().sidePicker(anchor, now.s, now.p, key, side);
                    } });
                    const update = (now) => f.set(V().pairSides(now.s, now.p, key)[i] || "");
                    update(live());
                    this.updaters.push(update);
                    return f.node;
                });
                return h("div.sm-insp-pair", null, sides[0], h("span", null, "and"), sides[1]);
            }
            if (c.type === "bins") {
                const said = (now) => window.ScimapBins.text(c, (k) => V().effective(now.s, now.p, k));
                const f = U().field({ label: c.label, onOpen: (anchor) => {
                    const now = live();
                    window.ScimapBins.open(anchor, { control: V().control(now.s, key) || c, get: (k) => V().effective(now.s, now.p, k),
                        set: (patch) => V().setOpts(cell, p.id, patch) });
                } });
                f.set(said(live()));
                this.updaters.push((now) => f.set(said(now)));
                return f.node;
            }
            if (c.type === "segment") {
                const seg = U().segmented({ label: c.label, choices: c.choices.map((x) => ({ value: x.value, label: x.label })),
                    value: V().effective(s, p, key), onChange: (v) => put(v) });
                this.updaters.push((now) => seg.set(V().effective(now.s, now.p, key)));
                return seg.node;
            }
            if (c.type === "toggle") {
                // Shows what the view draws (a dot plot logs raw values by
                // default) and stores the choice either way.
                // `disabled`: why it cannot be turned on here (Significant only where no cut is reachable).
                const off = Boolean(c.disabled);
                const t = U().toggle({ label: c.label, on: !off && Boolean(V().effective(s, p, key)), onChange: (on) => put(on),
                    disabled: c.disabled || null });
                this.updaters.push((now) => t.set(!off && Boolean(V().effective(now.s, now.p, key))));
                return t.node;
            }
            if (c.type === "range") {
                const slider = this.slider(c, V().effective(s, p, key), (v) => put(v), key === "points");
                this.updaters.push((now) => slider.set(V().effective(now.s, now.p, key)));
                return slider.node;
            }
            return null;
        }

        // Core's one slider (views/slider.js), the image panel's: rail, fill,
        // a thumb with its halo, and a typeable number. Point size applies as
        // it is dragged (it never redraws); the rest on release.
        slider(c, value, onChange, live) {
            const mount = h("div.sm-insp-slider");
            let inst = null;
            let last = Number(value);
            const fire = (v) => { last = Number(v); onChange(last); };
            if (typeof window.PlexoraSlider === "function") {
                inst = new window.PlexoraSlider(mount, { min: c.min, max: c.max, step: c.step, value: Number(value), unit: c.unit || "",
                    // The row names it already: the label is the slider's accessible name only, not a second one.
                    ariaLabel: c.label, onInput: live ? fire : undefined, onChange: fire });
            } else {
                const input = h("input", { type: "range", min: c.min, max: c.max, step: c.step, value,
                    "aria-label": c.label, onchange: (e) => onChange(Number(e.target.value)) });
                mount.append(input);
                inst = { set: (v) => { input.value = v; } };
            }
            return { node: mount, set: (v) => {
                if (Math.abs(Number(v) - last) < 1e-9) return;
                last = Number(v);
                try { inst.set(Number(v), { silent: true }); } catch (_) { /* older slider */ }
            } };
        }

        exportSection(cur) {
            const { s, view } = cur;
            const cell = s.cell;
            const entry = () => {
                const now = V().current() || cur;
                // The page's own download entry: the shown image, and the groups a legend click hid.
                if (V().entryFor) return V().entryFor(now.s, now.p);
                return { name: now.p.id, view: now.p.view, opts: now.p.opts, title: now.view.name };
            };
            const formats = view.kind === "table" || view.kind === "rows" || view.kind === "related" ? [] : ["png", "svg", "pdf"];
            // An Image overlay: every download is the picture on the page -- the image, the cells, the links and
            // the density, without the controls -- not SCIMAP Pro's map alone (owner, 2026-12-11).
            // So is the map of where two types meet: its squares, its switches and the groups hidden.
            const embed = view.id === "overlay" || view.id === "areas_map" ? this.embedOf(cur) : null;
            const onPage = Boolean(embed && embed.exportFile);
            const tiles = formats.map((fmt) => h("button.sm-insp-format", { type: "button",
                "data-tooltip": onPage ? ({ png: "PNG: the map as on the page, with its legend",
                    svg: "SVG: the map as a picture; its scale bar and legend editable",
                    pdf: "PDF: the map as a picture; its scale bar and legend editable, each on its own layer" })[fmt]
                    : fmt.toUpperCase() + ", drawn by SCIMAP Pro",
                onclick: async () => {
                    if (!onPage) { this.ctx.figureFile(cell, entry(), fmt); return; }
                    const now = this.embedOf(V().current() || cur) || embed;
                    const blob = await now.exportFile(fmt);
                    if (!blob) return;
                    const url = URL.createObjectURL(blob);
                    const a = h("a", { href: url, download: (cur.view.name || "overlay").replace(/[^\w.-]+/g, "_") + "." + fmt });
                    document.body.append(a);
                    a.click();
                    a.remove();
                    setTimeout(() => URL.revokeObjectURL(url), 4000);
                } }, icon("download", "xs"), h("span", null, fmt.toUpperCase())));
            tiles.push(h("button.sm-insp-format", { type: "button", "data-tooltip": "The plotted numbers",
                onclick: async () => {
                    const now = V().current() || cur;
                    const done = await V().csv(cell.id, now.p.id).catch(() => false);
                    if (!done) this.ctx.csvFor(cell);
                } }, icon("table", "xs"), h("span", null, "CSV")));
            return this.section("export", "Export", [h("div.sm-insp-formats", null, tiles)]);
        }

        // -- the foot: the actions always in reach ----------------------------------------

        paintFoot(cur) {
            const { s, p, view } = cur;
            const cell = s.cell;
            const touched = set(p.opts).length > 0;
            const key = view.id + "/" + view.kind + "/" + touched;
            if (this.footKey === key) return;
            this.footKey = key;
            this.footHost.textContent = "";
            // The Guide, at the foot of the sidebar whatever it shows.
            const guide = this.ctx.guideButton ? this.ctx.guideButton(true) : null;
            if (guide) this.footHost.append(guide, h("span.sm-insp-foot-rule", { "aria-hidden": "true" }));
            if (view.kind !== "embedding") {
                this.footHost.append(h("button.sm-insp-reset.is-view-reset", { type: "button", disabled: !touched || null,
                    "aria-label": "Reset view", "data-tooltip": touched ? "Back to how this view first drew" : null,
                    onclick: () => { const now = V().current() || cur; V().reset(cell.id, now.p.id); } },
                icon("undo", "sm"), h("span", null, "Reset view")));
            }
            this.footHost.append(h("span.sm-spacer"));
            if (view.kind !== "table" && view.kind !== "embedding") {
                this.footHost.append(h("button.sm-insp-icon", { type: "button", "aria-label": "Copy the SCIMAP Pro call",
                    "data-tooltip": "Copy the SCIMAP Pro call", "data-tooltip-align": "right",
                    onclick: () => { const now = V().current() || cur; this.copyCall(cell, now.p); } }, icon("copy")));
            }
            if (view.kind !== "table") {
                this.footHost.append(h("button.sm-insp-fb", { type: "button", "data-tooltip": "Send this plot to a figure",
                    "data-tooltip-align": "right",
                    onclick: (e) => {
                        const now = V().current() || cur;
                        this.ctx.sendToFigure(e.currentTarget, cell, { name: now.p.id, view: now.p.view, opts: now.p.opts, title: now.view.name });
                    } }, icon("figure", "sm"), h("span", null, "Figure Builder")));
            }
        }

        async copyCall(cell, p) {
            const text = await V().call(cell.id, p.id).catch(() => "");
            if (!text) { this.ctx.toast("This view has no call to copy."); return; }
            try {
                await navigator.clipboard.writeText(text);
                this.ctx.toast("Copied: " + (text.length > 70 ? text.slice(0, 70) + "…" : text));
            } catch (_) {
                this.ctx.toast(text);
            }
        }

        // -- the UMAP's embedding ------------------------------------------------------------

        /** The panel's own scatter (a tissue map, a PCA), else the UMAP step's; null before it is drawn. */
        embedOf(cur) {
            // The UMAP's own view first: the panel may still hold the tissue map it showed before.
            return (cur.s.hooks.instance && cur.p.view === "embedding" && cur.s.hooks.instance(cur.p.id))
                || (window.ScimapViews.scatterOf && window.ScimapViews.scatterOf(cur.s.cell.id, cur.p.id)) || null;
        }

        embeddingSections(cur) {
            const embed = this.embedOf(cur);
            this.shownEmbed = embed;
            const data = [];
            const display = [];
            if (embed) {
                // Color by is on the plot, and only there (owner, 2026-12-28). The colour map is the plot's too: this
                // control asks it to change, and follows what it draws.
                const cm = window.ScimapColormaps;
                const strip = cm && embed.setCmap ? cm.strip({ value: embed.cmapName(), tip: "data-tooltip",
                    onChange: (name) => embed.setCmap(name) }) : null;
                const cmapRow = strip ? this.row("Color map", strip.node) : null;
                const continuous = () => Boolean(embed.isContinuous && embed.isContinuous());
                if (cmapRow) cmapRow.hidden = !continuous();
                const follow = () => {
                    if (strip) strip.set(embed.cmapName());
                    if (cmapRow) cmapRow.hidden = !continuous();
                };
                if (embed.root) {
                    embed.root.addEventListener("sm-emb-display", follow);
                    this.unfill = () => embed.root.removeEventListener("sm-emb-display", follow);
                }
                display.push(this.row("Point size", this.slider({ min: 0.3, max: 3, step: 0.1, unit: "×", label: "Point size" },
                    (embed.pointScale ? embed.pointScale() : embed.settings && embed.settings.pointScale) || 1,
                    (v) => embed.setPointScale(v), true).node));
                if (cmapRow) display.push(cmapRow);
            }
            // The view's own settings beside them: a distance map's kind of
            // cell, a gene map's gene, the image (point size and the colour map are above).
            const { s, p, view } = cur;
            (view.controls || []).filter((k) => k !== "color" && k !== "points" && k !== "cmap" && !(view.on_plot || []).includes(k)).forEach((key) => {
                const c = V().control(s, key);
                const made = c && this.control(s, p, key, c);
                // A distance map's Linear / Log is how it is drawn: under Display, as on the other distance views.
                if (made) (c.section === "statistic" || c.section === "style" ? display : data).push(this.row(c.label, made, c.note));
            });
            const bus = window.PlexoraCellSelection;
            if (bus) {
                display.push(this.row("Selection", U().segmented({ label: "How the selection shows", value: bus.mode(),
                    choices: [{ value: "highlight", label: "Highlight" }, { value: "dim", label: "Dim" }, { value: "only", label: "Only" }],
                    onChange: (v) => bus.setMode(v) }).node, "How the selected cells stand out on the plot"));
            }
            let annotate = null;
            if (embed && embed.attachPanel) {
                this.annotateHost = h("div.sm-emb.is-light.sm-insp-annotate");
                embed.attachPanel(this.annotateHost);
                this.attached = embed;
                annotate = this.section("annotate", "Annotate", [this.annotateHost], this.countText(embed));
            }
            return [this.section("data", "Data", data), this.section("display", "Display", display),
                annotate, this.exportSection(cur), this.readSection(cur)];
        }

        countText(embed) {
            return embed.selected ? Number(embed.selected).toLocaleString("en-US") + " selected" : "";
        }

        paintCount() {
            if (this.attached) this.acc.setSub("annotate", this.countText(this.attached));
        }

        /** Open one section (Annotate, from the embedding's tag button). */
        openSection(id) {
            if (!this.acc.sections.has(id)) return;
            if (!this.acc.isOpen(id)) this.acc.open(id);
            const node = this.acc.sections.get(id).node;
            setTimeout(() => { if (node.isConnected) node.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, 240);
        }

        detachAnnotate() {
            if (this.attached && this.attached.detachPanel) this.attached.detachPanel(this.annotateHost);
            this.attached = null;
            this.annotateHost = null;
            if (this.unfill) this.unfill();
            this.unfill = null;
        }
    }

    return { Inspector };
})();
