// The plot sidebar follows the step in view; the rail of steps beside the notebook.
//
// Which step the sidebar shows, as the notebook scrolls:
//   - A click on a plot pins the sidebar to that plot (a "Pinned" chip in its
//     head). It stays pinned until the chip's x, Escape, a click anywhere in
//     the notebook that is not on a plot, or until the pinned step has scrolled
//     wholly out of view.
//   - Otherwise it shows the step that crosses the reading line, 30% down the
//     notebook's visible height. The step it shows keeps the place while it is
//     within the band around the line (25% to 35%), so two steps meeting at
//     the line do not trade places; with no step on the line, or only a
//     folded one beside an open step, the one with the most of itself in
//     view. A change waits for the scroll to settle.
//   - A step clicked in (its settings, its Run) is shown at once, until the
//     person scrolls.
//   - At the top of a notebook that scrolls, with no steps, or on Prepare, it
//     shows the notebook summary.
//   - A step just added, or gone to from the rail, is shown at once wherever
//     it stands, until the person scrolls or clicks elsewhere in the notebook.
//   - It never changes while the pointer is over the sidebar, focus is inside
//     it, or one of its menus is open; it catches up once they are left.
//
// Everything is measured by IntersectionObservers on the notebook's scroller:
// nothing here reads layout on scroll. The rail is one small mark per step,
// by state, at the column's left edge; a click scrolls to that step.
window.ScimapFollow = (function () {
    "use strict";

    const dom = () => window.ScimapDom;
    // The reading line, and the band around it a shown step keeps its place in.
    const LINE = 0.3;
    const BAND = [0.25, 0.35];
    // The height (px) of a folded step's row, at most.
    const FOLDED = 90;
    // How long the candidate must hold before the sidebar changes.
    const SETTLE = 160;
    /** How long a step gone to is kept in place while the ones above it draw (ms). */
    const HOLD = 6000;

    // -- the rules, pure (tests drive them with plain data) -----------------------------

    /**
     * The step the sidebar follows, or null for the notebook summary.
     * `s`: `{order, line, band, visible, current, atTop, scrollable, lead}` --
     * the steps in notebook order, the ids crossing the line, those within
     * the band, `{id: visible height}`, the step shown now, whether the
     * notebook is scrolled to its top and can scroll, and a step just gone
     * to from the rail or the summary (it holds until the person scrolls).
     */
    function decide(s) {
        const order = s.order || [];
        if (!order.length) return null;
        if (s.lead && order.includes(s.lead)) return s.lead;
        if (s.atTop && s.scrollable) return null;
        const has = (set, id) => Boolean(set && (set.has ? set.has(id) : set.includes(id)));
        const vis = s.visible || new Map();
        const seen = (id) => (vis.get ? vis.get(id) : vis[id]) || 0;
        let best = null;
        order.forEach((id) => { if (seen(id) > (best ? seen(best) : 0)) best = id; });
        // A folded step is one short row: where it lies on the line beside an open step in view, the open one is read.
        const folded = (id) => best && best !== id && seen(id) > 0 && seen(id) <= FOLDED && seen(best) >= 3 * seen(id);
        if (s.current && has(s.band, s.current) && !folded(s.current)) return s.current;
        const onLine = order.find((id) => has(s.line, id)) || order.find((id) => has(s.band, id));
        return onLine && !folded(onLine) ? onLine : best;
    }

    /**
     * The pin after `ev`: `{type: "plot", cell, panel}` pins that plot; a
     * `press` in the notebook off a plot, `escape` and `unpin` let go; `gone`
     * (a step wholly out of view) lets go when it is the pinned one. A press
     * in the sidebar changes nothing.
     */
    function pinNext(pin, ev) {
        if (!ev) return pin;
        if (ev.type === "plot") return { cell: ev.cell, panel: ev.panel };
        if (ev.type === "press") return ev.inSidebar ? pin : null;
        if (ev.type === "escape" || ev.type === "unpin") return null;
        if (ev.type === "gone") return pin && pin.cell === ev.cell ? null : pin;
        if (ev.type === "removed") return pin && !(ev.cells || []).includes(pin.cell) ? null : pin;
        return pin;
    }

    /** A step's mark on the rail: done, outdated, failed, running or idle. */
    function railState(cell) {
        const kit = window.ScimapKit;
        const s = kit ? kit.stateOf(cell.state, cell) : (cell.state || "idle");
        if (s === "needs_fixing" || s === "failed") return "failed";
        if (s === "outdated") return "outdated";
        if (s === "running" || s === "queued") return "running";
        if (s === "done") return "done";
        return "idle";
    }

    /** "Needs attention": failed, out-of-date and Keep-or-Switch steps, in notebook order. */
    function attention(cells, tools) {
        const kit = window.ScimapKit;
        const out = [];
        (cells || []).forEach((cell, i) => {
            const s = kit ? kit.stateOf(cell.state, cell) : cell.state;
            let why = null;
            let tone = "warn";
            if (s === "failed") { why = "Failed"; tone = "failed"; }
            else if (cell.state === "outdated" && cell.derived && cell.derived.switch) why = "Keep or switch";
            else if (s === "needs_fixing") { why = "Needs fixing"; tone = "failed"; }
            else if (s === "outdated") why = "Out of date";
            // The slide effect check (server: slide.notes): a strong verdict nothing has corrected yet.
            else if (cell.slide_note && cell.slide_note.attention) why = cell.slide_note.attention;
            if (!why) return;
            const tool = (tools || {})[cell.tool] || { name: cell.tool };
            out.push({ id: cell.id, index: i + 1, name: named(cell, tools), icon: tool.icon, why, tone });
        });
        return out;
    }

    /** What the page calls a step: its tool, or the SCIMAP Pro function it runs. */
    function named(cell, tools) {
        const fn = cell.function;
        return fn && fn.key && fn.name ? fn.name : cell.named || ((tools || {})[cell.tool] || { name: cell.tool }).name;
    }

    /** "Found so far": the final card's computed lines (the server's `workflow.found`), at most `max`. */
    function found(workflow, cells, tools, max) {
        const by = new Map((cells || []).map((c, i) => [c.id, { cell: c, index: i + 1 }]));
        return ((workflow || {}).found || [])
            .filter((s) => s && s.kind === "computed" && s.text && by.has(s.cell))
            .slice(0, max || 3)
            .map((s) => {
                const at = by.get(s.cell);
                return { text: s.text, full: s.full || null, cell: s.cell, index: at.index,
                    name: named(at.cell, tools) };
            });
    }

    /**
     * "Next": one suggestion. A guided analysis names the step it is on; a
     * Custom notebook the first "Suggested next" of its last finished step
     * (scimapCells.js nextSteps, the server's list); an empty one its first
     * start card. `o`: `{guided, stage, cells, suggest(cell), start, availability, tools}`.
     */
    function nextUp(o) {
        if (o.guided) {
            const st = o.stage;
            if (!st) return null;
            return { kind: "stage", id: st.id, label: "Step " + st.index + " · " + st.title, why: st.summary || "" };
        }
        const cells = o.cells || [];
        const last = cells.slice().reverse().find((c) => c.state === "done" && c.tool !== "prepare")
            || cells.find((c) => c.tool === "prepare" && c.state === "done");
        if (last && o.suggest) {
            const first = (o.suggest(last) || [])[0];
            if (first) {
                const tool = (o.tools || {})[first.tool] || { name: first.tool };
                return { kind: "tool", tool: first.tool, params: first.params || {}, after: last.id,
                    label: tool.name, icon: tool.icon, why: first.why || tool.summary || "" };
            }
        }
        const prepared = cells.some((c) => c.tool === "prepare" && c.state === "done");
        if (prepared && cells.length <= 1) {
            const a = o.availability || {};
            const card = (o.start || []).find((s) => a[s.id] && a[s.id].enabled);
            if (card) return { kind: "start", tool: card.id, label: card.title, icon: card.icon, why: card.text || "" };
        }
        return null;
    }

    /**
     * A step that has not run, its settings in short: `[label, value]` of its
     * main fields as the form shows them now (a column left to choose reads
     * the form's default), at most `max`. Advanced fields, names and seeds
     * stay in the step's own form.
     */
    function settings(tool, params, work, cell, max) {
        const SKIP = new Set(["label", "seed", "layer", "text", "representation"]);
        const p = params || {};
        const c = cell || {};
        const out = [];
        const shownIf = (f) => !f.show_if || Object.entries(f.show_if).every(([k, v]) => {
            const field = (tool.fields || []).find((x) => x.name === k);
            const now = p[k] !== undefined && p[k] !== null ? p[k] : field ? field.default : undefined;
            return Array.isArray(v) ? v.includes(now) : now === v;
        });
        (tool.fields || []).forEach((f) => {
            if (out.length >= (max || 5) || SKIP.has(f.kind) || f.group === "advanced" || f.display || f.show_if_area || f.show_if_several || f.show_if_chance || !shownIf(f)) return;
            let v = p[f.name] !== undefined && p[f.name] !== null && p[f.name] !== "" ? p[f.name] : f.default;
            let text = "";
            const none = (x) => x === null || x === undefined || x === "" || (Array.isArray(x) && !x.length);
            if (f.need && none(v) && none((c.choice_defaults || {})[f.name]) && none(((c.function || {}).defaults || {})[f.name])) {
                // The step waits for it: said here too, never left out.
                text = f.kind === "text" || f.kind === "literal" ? "Not set" : "None chosen";
            } else if (f.kind === "markers") {
                const all = ((work || {}).markers || []).length;
                text = Array.isArray(v) && v.length && v.length < all ? v.length + " of " + all : "All" + (all ? " " + all : "");
            } else if (f.kind === "column" || f.kind === "category") {
                const choices = (c.choices || {})[f.name] || [];
                if (v === null || v === undefined || v === "") v = f.optional ? null : ((c.choice_defaults || {})[f.name] || choices[choices.length - 1]);
                if (v === null || v === undefined) return;
                text = (f.name === "result" && (c.choice_names || {})[v]) || String(v);
            } else if (f.kind === "toggle") {
                text = v ? "On" : "Off";
            } else if (Array.isArray(v)) {
                if (!v.length) return;
                // Rules (Cell types) are read by their names.
                const names = v.map((x) => (x && typeof x === "object" ? x.name || "" : x)).filter((x) => x !== "");
                text = names.length <= 2 && names.length === v.length ? names.join(", ") : v.length + " chosen";
            } else if (v && typeof v === "object") {
                // A map (Name groups' names): how many are filled in, never "[object Object]" (2026-12-11).
                const set = Object.values(v).filter((x) => x !== null && x !== undefined && x !== "").length;
                if (!set) return;
                text = set + " set";
            } else {
                if (v === null || v === undefined || v === "") return;
                const choice = (f.choices || []).find((x) => (Array.isArray(x) ? x[0] : x) === v);
                // A length kept in pixels, as its field shows it: in µm where the pixel size is known.
                const C = f.unit === "px" ? window.ScimapCells : null;
                const per = C && C.umPerPx ? C.umPerPx({ work }) : null;
                if (per && !choice) { out.push([f.label, C.inUm(v, per) + " µm"]); return; }
                text = choice ? String(Array.isArray(choice) ? choice[1] : choice) : String(v) + (f.unit ? " " + f.unit : "");
            }
            out.push([f.label, text]);
        });
        return out;
    }

    /**
     * The notebook summary's parts from the page's context (`ctx`, as the
     * steps get it): the data in use (the top bar's own `dataEntry`), the
     * rows that need attention, what was found and the next step.
     */
    function summary(ctx) {
        // The page's view as it is now: `ctx.view` is the one the context was made with, and a run that
        // finished since (a new current version) left "Found so far" on the old result.
        const view = (ctx.ws && ctx.ws.view) || ctx.view || {};
        const nb = (ctx.notebook && ctx.notebook()) || view.notebook || { cells: [] };
        const work = (ctx.working && ctx.working()) || view.working || {};
        const Flow = window.ScimapWorkflow;
        const ws = ctx.ws;
        const guided = Boolean(ws && Flow && Flow.active(ws));
        const wf = view.workflow || {};
        const Cells = window.ScimapCells;
        // A subset in use is counted as itself: Passed quality said All cells' 231K (2026-12-11).
        const entry = ctx.dataEntry ? ctx.dataEntry() : null;
        const own = entry && entry.kind !== "main";
        return {
            data: { exists: Boolean(work.exists),
                cells: (own && entry.n_cells != null ? entry.n_cells : work.n_cells) || 0,
                images: own && entry.n_images != null ? entry.n_images : (work.images || []).length,
                markers: (work.markers || []).length, entry },
            attention: attention(nb.cells, ctx.tools),
            found: found(wf, nb.cells, ctx.tools, 3),
            next: nextUp({ guided, stage: guided && Flow.stage ? Flow.stage(ws, wf.current) : null, cells: nb.cells,
                suggest: Cells && Cells.nextSteps ? (cell) => Cells.nextSteps(cell, ctx) : null,
                start: view.start, availability: view.availability, tools: ctx.tools }),
        };
    }

    // -- the rail --------------------------------------------------------------------------

    class Rail {
        constructor(follow) {
            const { h } = dom();
            this.follow = follow;
            this.list = h("nav.sm-rail", { "aria-label": "Steps" });
            // Sticky at mid-height of the scroller, no height of its own: it never moves the steps.
            this.root = h("div.sm-rail-dock", { hidden: true }, this.list);
            this.key = null;
            this.buttons = new Map();
            this.on = null;
        }

        paint(cells, tools) {
            const key = cells.map((c) => c.id + ":" + railState(c) + ":" + c.tool).join("|");
            if (key === this.key) return;
            this.key = key;
            const { h } = dom();
            this.list.textContent = "";
            this.buttons.clear();
            this.root.hidden = cells.length <= 1;
            this.list.classList.toggle("is-dense", cells.length > 30);
            const kit = window.ScimapKit;
            cells.forEach((cell, i) => {
                const name = named(cell, tools);
                const state = railState(cell);
                const word = state === "done" ? "" : kit ? kit.stateWord(cell.state, cell) : "";
                const num = String(i + 1).padStart(2, "0");
                const b = h("button.sm-rail-step.is-" + state, { type: "button", "data-cell": null,
                    "data-step": cell.id, "aria-label": "Step " + num + ", " + name + (word ? ", " + word : ""),
                    "data-tooltip": num + "  " + name + (word ? " · " + word : ""),
                    onclick: () => this.follow.open(cell.id) }, h("span.sm-rail-mark", { "aria-hidden": "true" }));
                this.buttons.set(cell.id, b);
                this.list.append(b);
            });
            this.mark(this.on);
        }

        mark(id) {
            this.on = id || null;
            this.buttons.forEach((b, k) => {
                const on = k === this.on;
                b.classList.toggle("is-current", on);
                if (on) b.setAttribute("aria-current", "step");
                else b.removeAttribute("aria-current");
            });
        }
    }

    // -- following ---------------------------------------------------------------------------

    class Follow {
        constructor(ws) {
            this.ws = ws;
            this.pin = null;
            this.lead = null;
            this.nodes = new Map();
            this.line = new Set();
            this.band = new Set();
            this.visible = new Map();
            this.atTop = true;
            this.candidate = undefined;
            this.applied = undefined;
            this.timer = null;
            this.rail = new Rail(this);
        }

        attach(main, column) {
            const { h } = dom();
            this.main = main;
            this.column = column;
            this.top = h("div.sm-follow-top", { "aria-hidden": "true" });
            main.prepend(this.rail.root);
            main.prepend(this.top);
            const io = typeof IntersectionObserver === "function";
            if (io) {
                const pct = (f) => Math.round(f * 1000) / 10 + "%";
                const margin = (a, b) => "-" + pct(a) + " 0px -" + pct(1 - b) + " 0px";
                this.areaIo = new IntersectionObserver((e) => this.onArea(e), { root: main, threshold: [0, 0.1, 0.25, 0.5, 0.75, 1] });
                this.lineIo = new IntersectionObserver((e) => this.onSet(e, this.line),
                    { root: main, rootMargin: margin(LINE, LINE + 0.004), threshold: 0 });
                this.bandIo = new IntersectionObserver((e) => this.onSet(e, this.band),
                    { root: main, rootMargin: margin(BAND[0], BAND[1]), threshold: 0 });
                this.topIo = new IntersectionObserver((e) => {
                    this.atTop = e[e.length - 1].isIntersecting;
                    this.schedule();
                }, { root: main, threshold: 0 });
                this.topIo.observe(this.top);
            }
            this.onPress = (e) => this.press(e);
            column.addEventListener("pointerdown", this.onPress, true);
            // The person scrolling lets go of a step gone to from the rail.
            this.onUser = (e) => {
                if (e.type === "keydown" && (!/^(ArrowUp|ArrowDown|PageUp|PageDown|Home|End| )$/.test(e.key)
                    || /^(INPUT|TEXTAREA|SELECT)$/.test((e.target && e.target.tagName) || ""))) return;
                if (e.type === "pointerdown" && e.target !== main) return;
                if (this.lead) { this.lead = null; this.schedule(); }
            };
            ["wheel", "touchstart", "pointerdown"].forEach((t) => main.addEventListener(t, this.onUser, { passive: true }));
            document.addEventListener("keydown", this.onUser, { passive: true });
        }

        destroy() {
            clearTimeout(this.timer);
            clearTimeout(this.retry);
            [this.areaIo, this.lineIo, this.bandIo, this.topIo].forEach((o) => { if (o) o.disconnect(); });
            if (this.column) this.column.removeEventListener("pointerdown", this.onPress, true);
            if (this.main) ["wheel", "touchstart", "pointerdown"].forEach((t) => this.main.removeEventListener(t, this.onUser));
            document.removeEventListener("keydown", this.onUser);
            this.rail.root.remove();
            if (this.top) this.top.remove();
            this.nodes.clear();
        }

        cells() { return (this.ws.view && this.ws.view.notebook && this.ws.view.notebook.cells) || []; }

        // The column was painted: watch the steps' nodes as they are now, and the rail.
        sync() {
            const cells = this.cells();
            const ids = new Set(cells.map((c) => c.id));
            for (const [id, node] of this.nodes) {
                const now = this.ws.cellNodes.get(id);
                if (!ids.has(id) || now !== node) {
                    this.unwatch(node);
                    this.nodes.delete(id);
                    if (!ids.has(id)) { this.line.delete(id); this.band.delete(id); this.visible.delete(id); }
                }
            }
            cells.forEach((c) => {
                const node = this.ws.cellNodes.get(c.id);
                if (node && !this.nodes.has(c.id)) {
                    this.nodes.set(c.id, node);
                    [this.areaIo, this.lineIo, this.bandIo].forEach((o) => { if (o) o.observe(node); });
                }
            });
            const pin = pinNext(this.pin, { type: "removed", cells: Array.from(ids) });
            if (pin !== this.pin) this.setPin(pin);
            if (this.lead && !ids.has(this.lead)) this.lead = null;
            this.rail.paint(cells, this.ws.tools);
            // A step drawn again is a new node: the one that stands out still does.
            if (this.ws.focus) this.ws.focus.paint();
            this.schedule();
            this.catchUp();
        }

        unwatch(node) {
            [this.areaIo, this.lineIo, this.bandIo].forEach((o) => { if (o) o.unobserve(node); });
        }

        idOf(entry) {
            const id = entry.target.dataset.cell;
            return this.nodes.get(id) === entry.target ? id : null;
        }

        onArea(entries) {
            entries.forEach((e) => {
                const id = this.idOf(e);
                if (!id) return;
                if (e.isIntersecting) this.visible.set(id, e.intersectionRect.height);
                else {
                    // It scrolled out of view. (A step just added is first measured below the fold: not that.)
                    const left = this.visible.delete(id);
                    if (left && this.lead === id) this.lead = null;
                    // The pinned step has scrolled wholly out of view: the sidebar follows again.
                    if (this.pin && this.pin.cell === id) this.setPin(pinNext(this.pin, { type: "gone", cell: id }));
                }
            });
            this.schedule();
        }

        onSet(entries, set) {
            entries.forEach((e) => {
                const id = this.idOf(e);
                if (!id) return;
                if (e.isIntersecting) set.add(id);
                else set.delete(id);
            });
            this.schedule();
        }

        decideNow() {
            const main = this.main;
            return decide({ order: this.cells().map((c) => c.id), line: this.line, band: this.band,
                visible: this.visible, current: this.applied, atTop: this.atTop, lead: this.lead,
                // Read in an observer's callback or a click, never per scroll frame.
                scrollable: Boolean(main && main.scrollHeight > main.clientHeight + 40) });
        }

        // A new candidate waits SETTLE ms; one that goes back to the shown step cancels the wait.
        schedule(now) {
            const next = this.decideNow();
            if (now) {
                clearTimeout(this.timer);
                this.candidate = next;
                this.apply(next, true);
                return;
            }
            if (next === this.applied && this.applied !== undefined) {
                clearTimeout(this.timer);
                this.candidate = next;
                return;
            }
            if (next === this.candidate && this.timer) return;
            this.candidate = next;
            clearTimeout(this.timer);
            this.timer = setTimeout(() => { this.timer = null; this.apply(this.candidate); }, SETTLE);
        }

        /** The person is in the sidebar (typing, a menu, the pointer over it): it does not change under them. */
        busy() {
            const insp = this.ws.inspector;
            if (!insp || !insp.root.isConnected) return false;
            const root = insp.root;
            const act = document.activeElement;
            if (act && act !== document.body && root.contains(act)) return true;
            if (root.matches(":hover")) return true;
            // One of its own menus or pickers is open (its anchor is marked open; a folded section is not a menu).
            return Boolean(root.querySelector(".is-open:not(.sm-ui-acc), [aria-expanded=\"true\"]:not(.sm-ui-acc-head)"));
        }

        apply(id, force) {
            if (!force && this.busy()) {
                clearTimeout(this.retry);
                this.retry = setTimeout(() => this.apply(this.candidate === undefined ? id : this.candidate), 400);
                return;
            }
            this.applied = id;
            this.rail.mark(this.pin ? this.pin.cell : id);
            if (this.ws.focus) this.ws.focus.paint();
            this.show();
        }

        /** What the sidebar shows now: the pinned plot, the followed step, or the summary. */
        target() {
            if (this.pin) return { kind: "step", id: this.pin.cell };
            const id = this.applied;
            const cell = id ? this.cells().find((c) => c.id === id) : null;
            if (!cell || cell.tool === "prepare") return { kind: "summary" };
            return { kind: "step", id };
        }

        show() {
            const insp = this.ws.inspector;
            if (!insp) return;
            const views = window.ScimapViews;
            insp.setPinned(this.pin);
            if (this.pin) return;
            const t = this.target();
            insp.target = t;
            const sel = views.selected();
            if (t.kind === "step" && views.firstPanel(t.id)) {
                // A step with plots: the one of its plots last chosen, else its first.
                if (sel && sel.cellId === t.id && views.current()) return;
                views.select(t.id, views.firstPanel(t.id));
                return;
            }
            if (sel && sel.cellId) views.select(null, null);
            insp.paint();
        }

        /** The sidebar opened: it shows what is followed now. */
        opened() {
            if (this.applied === undefined) this.schedule(true);
            else this.show();
        }

        /** A step just drew its plots (or ran again): show what is followed now. */
        catchUp() {
            const insp = this.ws.inspector;
            if (!insp) return;
            const views = window.ScimapViews;
            if (this.pin) {
                insp.setPinned(this.pin);
                // The pinned step ran again: its plots come back.
                if (!views.current() && views.firstPanel(this.pin.cell)) {
                    const s = views.step(this.pin.cell);
                    const same = s && s.panels.some((p) => p.id === this.pin.panel);
                    views.select(this.pin.cell, same ? this.pin.panel : views.firstPanel(this.pin.cell));
                }
                return;
            }
            if (this.applied === undefined) return;
            const t = this.target();
            if (t.kind === "step" && views.firstPanel(t.id) && !(views.current() && views.selected().cellId === t.id)) this.show();
        }

        // -- pinning --------------------------------------------------------------------------

        setPin(pin) {
            const was = this.pin;
            this.pin = pin;
            if (was && !pin) {
                // Let go: the step in view takes the sidebar at once.
                this.applied = undefined;
                if (this.ws.inspector) this.ws.inspector.setPinned(null);
                this.schedule(true);
            } else if (pin) {
                this.lead = null;
                this.rail.mark(pin.cell);
                if (this.ws.focus) this.ws.focus.paint();
                if (this.ws.inspector) this.ws.inspector.setPinned(pin);
            }
        }

        pinTo(cell, panel) { this.setPin(pinNext(this.pin, { type: "plot", cell, panel })); }

        unpin() { if (this.pin) this.setPin(pinNext(this.pin, { type: "unpin" })); }

        press(e) {
            const t = e.target;
            const view = t && t.closest ? t.closest(".sm-view[data-panel]") : null;
            const step = view && view.closest("[data-cell]");
            if (view && step) { this.pinTo(step.dataset.cell, view.dataset.panel); return; }
            // The step worked in (its settings, its Run) is the one shown.
            const own = t && t.closest ? t.closest("[data-cell]") : null;
            const was = this.lead;
            this.lead = own && this.nodes.has(own.dataset.cell) ? own.dataset.cell : null;
            const pin = pinNext(this.pin, { type: "press", inSidebar: false });
            if (pin !== this.pin) this.setPin(pin);
            else if (this.lead !== was) this.schedule(Boolean(this.lead));
        }

        // -- going to a step --------------------------------------------------------------------

        /** A step gone to by its mark in the rail: it opens, a folded row shows nothing. */
        async open(id) {
            const cell = this.ws.view.notebook.cells.find((c) => c.id === id);
            if (cell && cell.collapsed) await this.ws.op({ op: "set_collapsed", id, collapsed: false });
            this.goTo(id);
        }

        /** Scroll `id` onto the reading line and show it; it holds until the person scrolls. */
        goTo(id) {
            const node = this.ws.cellNodes.get(id);
            if (!node || !this.main) return;
            this.ws.select(id);
            const place = (behavior) => {
                const m = this.main.getBoundingClientRect();
                const r = (this.ws.cellNodes.get(id) || node).getBoundingClientRect();
                const line = m.height * LINE;
                // A tall step's top near the top; a short one centred on the line.
                const want = r.height >= line ? 16 : line - r.height / 2;
                const top = Math.max(0, this.main.scrollTop + (r.top - m.top) - want);
                if (Math.abs(top - this.main.scrollTop) > 2) this.main.scrollTo({ top, behavior });
            };
            const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
            place(reduce ? "auto" : "smooth");
            this.holdAt(id, node, () => place("auto"));
            node.classList.add("is-flash");
            setTimeout(() => node.classList.remove("is-flash"), 900);
            this.lookAt(id);
        }

        /** The step the person ran has its result: bring it up where the result shows, if they have not scrolled
         *  or gone elsewhere since. Its plots opened below the fold, under the chat box. */
        ranHere(id) {
            if (this.lead !== id) return;
            setTimeout(() => { if (this.lead === id) this.goTo(id); }, 60);
        }

        /** Keep a step gone to where it was put while the steps around it still draw: a plot arriving above it
         *  pushed it down the page. For a few seconds, and never once the person scrolls or presses. */
        holdAt(id, node, place) {
            if (this.letGo) this.letGo();
            if (typeof ResizeObserver === "undefined" || !node.parentElement) return;
            const from = Date.now();
            const seen = new ResizeObserver(() => { if (Date.now() - from > 700) place(); });
            const events = ["wheel", "touchstart", "pointerdown", "keydown"];
            const stop = (e) => {
                // A plot chosen beside the step is no wish to go elsewhere.
                if (e && e.type === "pointerdown" && e.target && e.target.closest && e.target.closest(".sm-insp-cards")) return;
                seen.disconnect();
                clearTimeout(timer);
                events.forEach((e) => window.removeEventListener(e, stop, true));
                if (this.letGo === stop) this.letGo = null;
            };
            // Once the smooth scroll is over, and again whenever a step changes height.
            const timer = setTimeout(() => stop(), HOLD);
            this.letGo = stop;
            [...node.parentElement.children].forEach((n) => seen.observe(n));
            setTimeout(() => { if (this.letGo === stop) place(); }, 750);
            events.forEach((e) => window.addEventListener(e, stop, { capture: true, passive: true }));
        }

        /** Show `id` in the sidebar, letting go of a pin, wherever the step stands; it holds until the person scrolls. */
        lookAt(id) {
            if (this.pin) { this.pin = null; if (this.ws.inspector) this.ws.inspector.setPinned(null); }
            this.lead = id;
            this.schedule(true);
        }
    }

    return { decide, pinNext, railState, attention, found, nextUp, settings, summary, Rail, Follow, LINE, BAND, SETTLE };
})();
