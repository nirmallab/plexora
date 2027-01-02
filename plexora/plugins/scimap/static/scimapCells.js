// One notebook step ("cell"), in every state the design draws.
//
// A step is rendered from its server view (state, run, chips, choices) plus a
// small local state the page keeps per step (is its form open, which image a
// heatmap shows, the lasso). The workspace re-renders a step only when its
// server view changes, so typing in a field never loses focus to a poll.
//
// Every step carries the TV button in its head: look at this step's result
// on the tissue. It is there in every state that has something to show, and
// says why when it has not.
window.ScimapCells = (function () {
    "use strict";
    const { h, icon, button, iconButton, n, pct, seconds, clock, tildePath } = window.ScimapDom;
    const P = () => window.ScimapPlots;

    const NAMES_TOOL = "name_groups";

    // A label column wide enough for the longest name, within reason: an id
    // column of "0".."11" stays narrow, "CD4 T cells" is read whole.
    function labelWidth(labels, min, max) {
        const longest = Math.max(0, ...labels.map((l) => String(l).length));
        return Math.max(min || 40, Math.min(max || 140, Math.round(longest * 6.6 + 22)));
    }

    function num(i) {
        return String(i).padStart(2, "0");
    }

    // C1: the words are the one table in scimapKit.js; the cause is the tooltip.
    function statePill(state, cell) {
        const Kit = window.ScimapKit;
        const key = Kit.stateOf(state, cell);
        const kind = key === "needs_fixing" ? "failed" : key;
        const dot = !["cancelled", "idle"].includes(key);
        let label = Kit.STATES[key].word;
        if (state === "idle" && cell && cell.draftText) label = cell.draftText;
        if (state === "outdated" && cell && cell.imported) label = "Imported";
        const cause = cell && ["outdated", "needs_fixing"].includes(key) && cell.stale && cell.stale.reason;
        return h("span.sm-state.sm-state-" + kind + (dot ? "" : ".is-plain"), cause ? { "data-tooltip": cause } : null,
            dot ? h("span.sm-dot") : null, label === "Draft" ? icon("file", "xs") : null, label);
    }

    /** What View in tissue sends: the image the notebook's tissue plots show. */
    function imageBody(extra) {
        const image = window.ScimapImagePick ? window.ScimapImagePick.get() : null;
        return Object.assign(image ? { image } : {}, extra || {});
    }

    // "Data setting changed": a done step whose data setting changed since it ran
    // (`stale.kind == "data"`, server/facets.py). Keep as is hides the pill
    // for this session only: the result was made under the old setting, and
    // the next visit says so again.
    const KEPT = "plexora.scimap.dataKept";

    function keptKey(cell) {
        return cell.id + ":" + ((cell.stale && cell.stale.facet) || "") + ":" + ((cell.run && cell.run.run_id) || "");
    }

    function isKept(cell) {
        try { return (JSON.parse(window.sessionStorage.getItem(KEPT) || "[]") || []).includes(keptKey(cell)); } catch (err) { return false; }
    }

    function keep(cell) {
        try {
            const list = JSON.parse(window.sessionStorage.getItem(KEPT) || "[]") || [];
            list.push(keptKey(cell));
            window.sessionStorage.setItem(KEPT, JSON.stringify(list.slice(-200)));
        } catch (err) { /* the pill comes back on the next draw */ }
    }

    function dataChanged(cell, ctx) {
        if (cell.state !== "outdated" || !cell.stale || cell.stale.kind !== "data" || isKept(cell)) return null;
        return h("button.sm-data-changed", { type: "button", "aria-haspopup": "dialog",
            "data-tooltip": cell.stale.reason || "A data setting changed after this step ran",
            onclick: (e) => {
                e.stopPropagation();
                const pop = h("div.sm-dc-pop", { role: "dialog", "aria-label": "Data setting changed" },
                    h("strong", null, "Data setting changed"),
                    h("p", null, (cell.stale.reason || "A data setting this step reads changed after it ran.") +
                        " The result below was made with the old setting. Nothing is rerun until you choose to."),
                    h("div.sm-dc-actions", null,
                        button("Keep as is", { onclick: () => { window.ScimapUi.close(); keep(cell); ctx.rerender(cell.id); } }),
                        button("Run again", { kind: "primary", icon: "refresh", onclick: () => { window.ScimapUi.close(); ctx.run(cell.id); } })));
                window.ScimapUi.float(e.currentTarget, pop, { width: 300, align: "end" });
            } }, h("span.sm-dot"), "Data setting changed");
    }

    // -- the head ------------------------------------------------------------

    // A result-name chip narrower than this is hidden: "int…" names nothing; its tooltip holds the name.
    const CHIP_MIN = 56;
    const cramp = typeof ResizeObserver === "function" ? new ResizeObserver((entries) => entries.forEach((e) => {
        const el = e.target;
        if (!el.isConnected) { cramp.unobserve(el); return; }
        const chip = el.classList.contains("sm-code-chip");
        el.classList.toggle("is-cramped", chip ? subCramped(e.contentRect.width, el.scrollWidth, CHIP_MIN) : !fitSub(el, e.contentRect.width));
        // A cut name says itself in full on hover.
        if (chip) el.toggleAttribute("data-tooltip", el.scrollWidth > el.clientWidth + 1);
        if (chip && el.hasAttribute("data-tooltip")) el.setAttribute("data-tooltip", el.textContent);
    })) : null;

    function subCramped(width, needed, min) {
        return width < min && needed > Math.ceil(width) + 1;
    }

    /** The settings in short, as many whole ones as there is room for: "From phenotype · Median", never "Within 40 p…".
     *  The title's tooltip has them all. False where not one fits. */
    function fitSub(el, width) {
        if (!el.dataset.full) el.dataset.full = el.textContent;
        const parts = el.dataset.full.split(" · ");
        for (let k = parts.length; k; k -= 1) {
            el.textContent = parts.slice(0, k).join(" · ");
            if (el.scrollWidth <= Math.ceil(width) + 1) return true;
        }
        return false;
    }

    /** A code chip in the head: hidden where only a stub of it would show. */
    function codeChip(text) {
        const chip = h("span.sm-code-chip", null, text);
        if (cramp) cramp.observe(chip);
        return chip;
    }

    function head(cell, ctx, opts) {
        const tool = ctx.tools[cell.tool];
        const run = shownRun(cell);
        const label = run && run.effective ? run.effective.label : null;
        const local = ctx.local(cell.id);
        const parts = [
            h("span.sm-cell-num", null, num(ctx.index(cell.id))),
            icon(tool.icon),
            h("h2.sm-cell-title", null, (cell.function && cell.function.key && cell.function.name) || cell.named || tool.name),
        ];
        if (opts.settings) {
            // Settings take the step: the head says so and offers the way back.
            parts.push(h("span.sm-cell-sub", null, cell.tool === "prepare" ? "Settings · the projects, their samples and the working file"
                : "Settings · changes make a new version when you run"));
            const cog = iconButton("cog", "Close settings", (e) => { e.stopPropagation(); openSettings(cell, ctx); });
            cog.classList.add("sm-cog", "is-on");
            cog.setAttribute("aria-pressed", "true");
            parts.push(h("span.sm-spacer"), cog);
            parts.push(button("Close settings", { class: "sm-btn-sm",
                onclick: () => { local.settings = false; ctx.rerender(cell.id, true); } }));
            parts.push(deleteButton(cell, ctx));
            return h("div.sm-cell-head", null, parts);
        }
        // The result's name only where it tells two steps of the same tool apart (owner 2026-12-29, "declutter the
        // UI"); the title's tooltip has it otherwise.
        const twins = ((ctx.nb || {}).cells || []).filter((c) => c.tool === cell.tool && !c.function
            && (c.data_id || "main") === (cell.data_id || "main")).length > 1;
        if (label && twins && cell.tool !== "prepare" && cell.tool !== "composition" && cell.tool !== "expression") {
            parts.push(codeChip(label));
        }
        if (cell.tool === "prepare" && ctx.work.exists) parts.push(codeChip(ctx.work.file));
        const chip = dataChip(cell, ctx);
        if (chip) parts.push(chip);
        // The version chip: this step's history, once there is more than one to choose between (the menu always has it).
        const edited = Boolean(cell.edit && cell.edit.shown && cell.edit.chip);
        if (cell.versions && cell.tool !== "prepare" && (cell.versions > 1 || edited || local.history)) {
            const current = cell.version || cell.versions;
            parts.push(h("button.sm-version" + (edited ? ".is-edit" : "") + (local.history ? ".is-open" : ""), { type: "button",
                "aria-label": "History, version " + current + " of " + cell.versions, "aria-expanded": String(!!local.history),
                title: "History", onclick: (e) => { e.stopPropagation(); local.history = !local.history; if (local.history && cell.collapsed) ctx.op({ op: "set_collapsed", id: cell.id, collapsed: false }); ctx.rerender(cell.id, true); } },
            // v1-edit (owner 2026-12-16): the groups as merged in Related, said on hover.
            edited ? cell.edit.chip : "v" + current, icon(local.history ? "chevD" : "history", "xs")));
            if (edited) parts[parts.length - 1].setAttribute("data-tooltip", cell.edit.said || "");
        }
        // "Showing v2 (v3 was cancelled)": never cut off like the settings beside it.
        if (opts.showing) parts.push(h("span.sm-cell-showing", null, opts.showing));
        // The settings in short; where the head has no room it gives way, and
        // the title still says it on hover.
        // A result taken over from another notebook says so in their place.
        const from = window.ScimapAssistant ? window.ScimapAssistant.source(cell) : null;
        const sub = from || h("span.sm-cell-sub", { "data-tooltip": opts.sub && opts.sub.length > 30 ? opts.sub : null }, opts.sub || "");
        if (opts.sub && cramp && !from) cramp.observe(sub);
        parts.push(sub);
        const named = label && !twins && cell.tool !== "prepare" ? "Result: " + label : "";
        const told = [opts.sub, named].filter(Boolean).join(" · ");
        if (told) parts[2].setAttribute("data-tooltip", told);
        // The TV: view this step in the image viewer -- until the step has a
        // result, whose footer row offers View in tissue (one action, once).
        // A step with nothing to show yet has no TV (owner's mock-up, 2026-12-06): its menu says why.
        const viewable = canView(cell, ctx);
        const hasFoot = Boolean(run) && cell.tool !== "prepare" && ["done", "outdated"].includes(cell.state);
        const tv = hasFoot || !viewable.ok ? null : h("button.sm-icon-btn.sm-tv", {
            type: "button",
            "aria-label": "View in tissue",
            title: viewable.ok ? "View in tissue" : viewable.why,
            disabled: !viewable.ok || null,
            onclick: () => ctx.viewInViewer(cell.id, imageBody()),
        }, icon("tv"));
        if (tv) parts.push(tv);
        // Prepare's head carries the data settings (coordinates, image matching): they set the data it prepared,
        // so not before it ran (an AnnData used in place has a working file before it is prepared).
        if (cell.tool === "prepare" && ctx.work.exists && cell.run && cell.state !== "running" && cell.state !== "queued") {
            const ds = h("button.sm-chip-btn.sm-data-settings", { type: "button", "aria-label": "Data settings",
                "data-tooltip": "Coordinates and image matching",
                onclick: (e) => { e.stopPropagation(); if (window.__scimap) window.__scimap.openDataSettings(); } },
            icon("sliders", "xs"), h("span", null, "Data settings"));
            parts.push(ds);
        }
        // Prepare's own settings are the setup, reached from its menu.
        if (cell.state !== "running" && cell.state !== "queued" && cell.tool !== "gate" && cell.tool !== "prepare" && cell.run) {
            const cog = iconButton("cog", "Settings", (e) => { e.stopPropagation(); openSettings(cell, ctx); });
            cog.classList.add("sm-cog");
            parts.push(cog);
        }
        // The step's own stale mark goes with the head's options, so a result
        // that needs fixing says so in the head (ARCHITECTURE-R5-06).
        let pill = statePill(cell.state, Object.assign({ stale: cell.stale }, opts));
        // A result that came with an imported .scimap file (QA-STATE-09).
        if (cell.state === "outdated" && cell.stale && cell.stale.kind === "imported") pill = statePill("outdated", { imported: true });
        const changed = dataChanged(cell, ctx);
        if (changed) pill = changed;
        // Gate cells: what is not saved yet, not whether it "ran".
        const gatePill = cell.tool === "gate" && !["running", "queued", "failed"].includes(cell.state)
            ? window.ScimapGate.pill(cell, ctx) : null;
        if (gatePill) pill = gatePill;
        else if (run && ["done", "outdated"].includes(cell.state) && !changed) {
            // The state is also the way to when, where and with what it ran
            // (how long it took is there, not in the head).
            const shown = pill;
            const took = run.seconds !== undefined && run.seconds !== null ? " · took " + seconds(run.seconds) : "";
            pill = h("button.sm-state-btn", { type: "button", "aria-label": "Run details", "data-tooltip": "Run details" + took,
                onclick: (e) => { e.stopPropagation(); runDetails(e.currentTarget, run, ctx); } }, shown);
        }
        // Who added it, when that was the assistant (scimapAssistant.js): the way back to the message.
        const mark = window.ScimapAssistant ? window.ScimapAssistant.mark(cell, ctx) : null;
        if (mark) parts.push(mark);
        parts.push(pill);
        if (opts.progress) {
            // Annotation's own progress, apart from the step's state.
            const total = local.total || 0;
            const done = Object.values((cell.params || {}).names || {}).filter((v) => String(v).trim()).length;
            local.ring = window.ScimapUi.ring(done, total);
            local.ringText = h("span", null, done + " / " + (total || "–") + " labeled");
            parts.push(h("span.sm-head-rule"), h("span.sm-progress-pill", null, local.ring.node, local.ringText));
        }
        if (cell.state === "queued") {
            parts.push(button("Remove from queue", { onclick: () => ctx.cancel(cell.id) }));
        } else {
            parts.push(iconButton(cell.collapsed ? "chevR" : "chevD",
                cell.collapsed ? "Expand step" : "Collapse step",
                () => fold(cell, ctx)));
        }
        if (cell.state !== "queued") {
            const menu = iconButton("dots", "Step menu", (e) => stepMenu(e.currentTarget, cell, ctx));
            parts.push(menu);
        }
        parts.push(deleteButton(cell, ctx));
        return h("div.sm-cell-head", null, parts);
    }

    /** The step's own delete, last in its head: one click, no question,
     *  undone by the toast, Z, or "Restore a deleted step". */
    function deleteButton(cell, ctx) {
        const ok = canDelete(cell, ctx);
        const why = cell.state === "running" || cell.state === "queued" ? "Stop the step to delete it"
            : "Delete the other steps first: they all read Prepare's file";
        return h("button.sm-icon-btn.sm-cell-x", { type: "button", "aria-label": "Delete step",
            "data-tooltip": ok ? "Delete step" : why, disabled: !ok || null,
            onclick: (e) => { e.stopPropagation(); ctx.deleteStep(cell.id); } }, icon("x"));
    }

    /** The data a step works on, once the notebook has more than the prepared
     *  data: a click lists the others to switch to (the result goes outdated). */
    function dataChip(cell, ctx) {
        const data = (ctx.view && ctx.view.data) || [];
        if (cell.tool === "prepare" || data.length < 2) return null;
        const mine = cell.data_id || "main";
        const entry = data.find((d) => d.id === mine);
        const madeHere = cell.tool === "subset" ? "d_" + cell.id : null;
        const name = entry ? entry.name + (entry.n_cells ? " · " + n(entry.n_cells) + " cells" : "") : "Data removed";
        // On the chip, short: "QC'd · 338K cells" (owner, 2026-12-16); the full name and count on its tip and menu.
        const short = entry ? (CHIP_NAMES[entry.name] || entry.name) + (entry.n_cells ? " · " + compactCount(entry.n_cells) + " cells" : "")
            : "Data removed";
        const chip = h("button.sm-data-chip" + (mine !== "main" ? ".is-subset" : "") + (!entry || entry.missing ? ".is-missing" : ""), {
            type: "button", "aria-label": "Data: " + name + ". Choose other data",
            "data-tooltip": (cell.tool === "subset" ? "The data this subset is made from" : "The data this step works on") + ": " + name,
            onclick: (e) => {
                e.stopPropagation();
                ctx.menu(e.currentTarget, data.filter((d) => d.id !== madeHere).map((d) => ({
                    label: d.name + (d.n_cells ? " · " + n(d.n_cells) + " cells" : "") + (d.missing ? " · file missing" : ""),
                    icon: d.id === mine ? "check" : (d.kind === "main" ? "table" : "filter"),
                    disabled: d.id === mine,
                    onSelect: () => ctx.op({ op: "set_data", id: cell.id, data_id: d.id }),
                })));
            } }, icon(mine === "main" ? "table" : "filter", "xs"), h("span", null, short));
        return chip;
    }

    /** The data chip's shorter words for a long data name. */
    const CHIP_NAMES = { "Passed quality": "QC'd" };

    /** 337,647 as "338K", 1,234,567 as "1.2M": a count on a chip. */
    function compactCount(v) {
        const x = Number(v) || 0;
        return new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: x >= 1e6 ? 1 : 0 }).format(x);
    }

    /** "named clusters" -> "Named clusters"; a column a person named stays as written. */
    function capFirst(text) {
        const s = String(text || "");
        return /^[a-z]+( |$)/.test(s) ? s.charAt(0).toUpperCase() + s.slice(1) : s;
    }

    /** When, where and with what a run ran: behind the (i) in the head, not
     *  in every footer. */
    function runDetails(anchor, run, ctx) {
        const open = document.querySelector(".sm-run-pop");
        if (open) { open.remove(); if (open.dataset.for === run.run_id) return; }
        const sw = run.software || {};
        const when = run.finished_at || run.started_at;
        const rows = [
            ["Ran", (when ? new Date(when * (when < 1e12 ? 1000 : 1)).toLocaleString("en-US", { month: "short", day: "numeric",
                hour: "2-digit", minute: "2-digit" }) + " · " : "") + seconds(run.seconds)],
            ["Where", run.node ? "data node " + run.node : "this computer"],
            sw.scimappro ? ["SCIMAP Pro", sw.scimappro] : null,
            sw.plexora ? ["Plexora", sw.plexora] : null,
            sw.python ? ["Python", sw.python] : null,
            run.effective && run.effective.seed !== undefined && run.effective.seed !== null ? ["Seed", String(run.effective.seed)] : null,
            run.effective && run.effective.label ? ["Writes", run.effective.label] : null,
        ].filter(Boolean);
        const pop = h("div.sm-run-pop", { role: "dialog", "aria-label": "Run details" },
            rows.map(([k, v]) => h("div.sm-run-pop-row", null, h("span", null, k), h("span", null, v))));
        pop.dataset.for = run.run_id;
        const root = anchor.closest(".sm-workspace") || document.body;
        root.append(pop);
        const r = anchor.getBoundingClientRect();
        const box = root.getBoundingClientRect();
        pop.style.top = (r.bottom - box.top + root.scrollTop + 6) + "px";
        pop.style.left = Math.max(8, r.right - box.left - pop.offsetWidth) + "px";
        const away = (e) => {
            if (pop.contains(e.target) || anchor.contains(e.target)) return;
            pop.remove();
            document.removeEventListener("pointerdown", away, true);
        };
        setTimeout(() => document.addEventListener("pointerdown", away, true), 0);
    }

    function openSettings(cell, ctx) {
        // Prepare's settings are its guided setup, a page of their own.
        if (cell.tool === "prepare") { ctx.openSetup("review"); return; }
        const local = ctx.local(cell.id);
        // The cog toggles: a second press puts the step back.
        local.settings = !local.settings;
        local.history = false;
        if (local.settings && cell.collapsed) ctx.op({ op: "set_collapsed", id: cell.id, collapsed: false });
        ctx.rerender(cell.id, true);
    }

    // Prepare goes last (every other step reads its file); a running step is
    // stopped first.
    function canDelete(cell, ctx) {
        if (cell.state === "running" || cell.state === "queued") return false;
        return !(cell.tool === "prepare" && ctx.nb.cells.length > 1);
    }

    function canView(cell, ctx) {
        if (!ctx.work.exists) return { ok: false, why: "Prepare the data first" };
        if (cell.tool === "prepare") return { ok: true };
        if (!shownRun(cell)) return { ok: false, why: "Run this step first" };
        if (cell.tool === "custom_plot") return { ok: false, why: "A plot drawn by code names no cells to show" };
        return { ok: true };
    }

    /** The person folds or unfolds a step; opening one that has a result is looking at it (usage counts). */
    function fold(cell, ctx, collapsed = !cell.collapsed) {
        if (!collapsed && shownRun(cell)) {
            window.PlexoraTelemetry?.use("notebook.result.view");
            if (cell.tool === "celltypes" && ctx.ws) window.ScimapApi?.usage?.(ctx.ws.notebookId, "phenotype_review");
        }
        return ctx.op({ op: "set_collapsed", id: cell.id, collapsed });
    }

    function shownRun(cell) {
        const run = cell.run || {};
        if (run.status === "done") return run;
        if (run.previous && run.previous.status === "done") return run.previous;
        return null;
    }

    function stepMenu(anchor, cell, ctx) {
        const items = [];
        const run = shownRun(cell);
        if (cell.state !== "running") {
            items.push({ label: run ? "Run again" : "Run", icon: "play", onSelect: () => ctx.run(cell.id) });
        }
        if (cell.state !== "running" && cell.state !== "queued" && cell.tool !== "gate") {
            items.push({ label: "Settings", icon: "cog", onSelect: () => openSettings(cell, ctx) });
        }
        if (cell.versions && cell.tool !== "prepare") {
            items.push({ label: "History", icon: "history", onSelect: () => { ctx.local(cell.id).history = true; ctx.rerender(cell.id, true); } });
        }
        items.push({ label: "View in tissue", icon: "tv", disabled: !canView(cell, ctx).ok,
                     onSelect: () => ctx.viewInViewer(cell.id, imageBody()) });
        // One Guide: the step's video, what it does, and Show me how. A step no video covers keeps its
        // introduction and its walk-through as two items.
        const guide = window.ScimapGuide;
        const film = Boolean(guide && guide.covered(cell.tool));
        if (film) items.push({ label: "Guide", icon: "compass", onSelect: () => guide.openTool(ctx.ws, cell.tool, { cell }) });
        // A guided step's introduction, again.
        const about = !film && ctx.aboutStep ? ctx.aboutStep(cell) : null;
        if (about) items.push({ label: "About this step", icon: "info", onSelect: about });
        // A step whose tool has a guide of its own can be walked through
        // here, starting at what this step has not done yet.
        if (!film && guide && guide.has(cell.tool)) {
            items.push({ label: "Guide me through " + (ctx.tools[cell.tool] || {}).name, icon: "compass",
                         onSelect: () => guide.forCell(cell) });
        }
        items.push({ sep: true });
        items.push({ label: "Move up", icon: "up", disabled: ctx.index(cell.id) <= 1,
                     onSelect: () => ctx.op({ op: "move_cell", id: cell.id, to: ctx.index(cell.id) - 2 }) });
        items.push({ label: "Move down", icon: "down", disabled: ctx.index(cell.id) >= ctx.nb.cells.length,
                     onSelect: () => ctx.op({ op: "move_cell", id: cell.id, to: ctx.index(cell.id) }) });
        items.push({ label: cell.collapsed ? "Expand" : "Collapse", icon: cell.collapsed ? "expand" : "collapse",
                     onSelect: () => fold(cell, ctx) });
        items.push({ label: "Duplicate", icon: "copy",
                     onSelect: () => ctx.addTool(cell.tool, cell.params, cell.id) });
        if (canDelete(cell, ctx)) items.push({ sep: true }, { label: "Delete step", icon: "trash", onSelect: () => ctx.deleteStep(cell.id) });
        ctx.menu(anchor, items);
    }

    // -- fields ----------------------------------------------------------------

    // A field shown only for one choice of another ("Resolution" for Leiden)
    // reads that other field's value, or its default when it was never set.
    // `show_if_area`: shown only while that other field reads ROIs, neighborhoods or aggregates (the server's
    // `cell.areas`), as Marker expression's comparison is.
    function visible(field, values, fields, cell, ctx) {
        // Clustering's and UMAP's Use: only once a Batch correction ran on this data (or a choice is kept).
        if (field.kind === "representation" && !(((cell && cell.choices) || {})[field.name] || []).length
            && !values[field.name]) return false;
        if (field.show_if_area) {
            const k = field.show_if_area;
            const column = values[k] || ((cell && cell.choice_defaults) || {})[k];
            if (!column || !((cell && cell.areas) || []).includes(column)) return false;
        }
        if (field.show_if_chance) {
            const k = field.show_if_chance;
            const result = values[k] || ((cell && cell.choice_defaults) || {})[k];
            if (!result || !((cell && cell.chance) || []).includes(result)) return false;
        }
        if (field.show_if_pairs) {
            // Between and And name a result's cell types; Marker, Toward and In cells (`side`) a polarization's
            // pairs; Values any other result's.
            const k = field.show_if_pairs;
            const held = cell && cell.pair_kinds;
            const parts = held && held[values[k] || (cell.choice_defaults || {})[k]];
            const sides = parts && !Array.isArray(parts);
            if (!held || !!field.side !== !!sides || (sides && !(field.side in parts))) return false;
            if (field.side === "which" && !parts.which.length) return false;
        }
        // Hotspots' Hot at once: only with several chosen (a step made before 2026-12-26 kept one name, not a list).
        if (field.show_if_several) {
            const picked = values[values.what === "marker" ? "marker" : "celltype"];
            if (!Array.isArray(picked) || picked.length < 2) return false;
        }
        if (field.show_if_set && !values[field.show_if_set]) return false;
        // An optional choice with nothing to choose from is left out, not shown empty (polarization's Split by).
        if (ctx && field.optional && field.of && !field.empty && ["category", "categories"].includes(field.kind) &&
            !values[field.name] && !categoryItems(field, cell, ctx, values).length) return false;
        // Compare groups' Groups: only a column of three or more has one to leave out.
        if (field.show_if_groups && ctx && categoryItems(field, cell, ctx, values).length < field.show_if_groups) return false;
        if (!field.show_if) return true;
        return Object.entries(field.show_if).every(([k, v]) => {
            const other = (fields || []).find((f) => f.name === k);
            const value = values[k] ?? (other ? other.default : null);
            return Array.isArray(v) ? v.includes(value) : value === v;
        });
    }

    function fieldControl(field, cell, ctx, values, refresh) {
        const set = (value, immediate) => {
            values[field.name] = value;
            const changed = { [field.name]: value };
            // A label picked from this column (Compare groups' Against) goes when the new column has no such label.
            ((ctx.tools[cell.tool] || {}).fields || []).filter((f) => f.kind === "category" && f.of === field.name).forEach((f) => {
                if (values[f.name] && !categoryItems(f, cell, ctx, values).includes(String(values[f.name]))) values[f.name] = changed[f.name] = null;
            });
            ((ctx.tools[cell.tool] || {}).fields || []).filter((f) => f.show_if_groups && f.of === field.name && values[f.name]).forEach((f) => {
                values[f.name] = changed[f.name] = null;
            });
            ctx.setParams(cell.id, changed, immediate);
            recheck(cell, ctx);
            // A choice other fields show or hide on (Cell polarization's Each other, Compare against) redraws the form.
            const reveals = ((ctx.tools[cell.tool] || {}).fields || []).some((f) => f.show_if && field.name in f.show_if);
            if (field.kind === "segmented" || field.kind === "column" || field.kind === "representation" || reveals) refresh();
        };
        // Run opens while what it waits for is typed, not only once the box is left.
        const typed = (input) => {
            if (field.need) input.addEventListener("input", () => { values[field.name] = input.value.trim() || null; recheck(cell, ctx); });
        };
        const value = values[field.name] ?? field.default;
        switch (field.kind) {
        case "segmented":
            return h("div.sm-seg", { role: "radiogroup", "aria-label": field.label },
                field.choices.map(([v, text]) => h("button", {
                    type: "button", role: "radio", "aria-checked": String(value === v),
                    onclick: () => set(v, true),
                }, text)));
        case "slider": {
            // Core's one slider (views/slider.js): rail, fill, thumb and a
            // typeable number, drag ticks to onInput, release to onChange.
            if (typeof window.PlexoraSlider === "function") {
                // The field's label is the row's own: the slider is named for screen readers only. Its
                // control takes a short width of its own (CSS `.is-slider`), so its help fits beside it.
                const mount = h("div.sm-slider", { style: { width: "100%" } });
                new window.PlexoraSlider(mount, { min: field.min, max: field.max, step: field.step,
                    value: Number(value), ariaLabel: field.label,
                    onInput: (v) => set(Number(v)), onChange: (v) => set(Number(v), true) });
                return h("div.sm-form-control.is-slider", null, mount);
            }
            const out = h("input.sm-input.is-number", { "aria-label": field.label, value: String(value),
                style: { width: "64px" }, inputmode: "decimal" });
            const range = h("input.sm-range", { type: "range", min: field.min, max: field.max, step: field.step,
                value: String(value), "aria-label": field.label });
            range.addEventListener("input", () => { out.value = range.value; set(Number(range.value)); });
            out.addEventListener("change", () => {
                const v = Math.min(field.max, Math.max(field.min, Number(out.value) || field.default));
                out.value = String(v);
                range.value = String(v);
                set(v, true);
            });
            return h("div.sm-form-control.is-slider", null, range, out);
        }
        case "number":
        case "seed": {
            // A length kept in pixels of a known size is shown and typed in µm (owner 2026-12-28); one nobody
            // changes stays exactly as it was kept.
            const per = field.unit === "px" ? umPerPx(ctx) : null;
            const bound = (v) => (v === undefined || v === null ? null : per ? inUm(v, per) : v);
            const input = h("input.sm-input.is-number", { type: "number", "aria-label": field.label,
                value: per && value !== null && value !== undefined && value !== "" ? inUm(value, per) : String(value ?? ""),
                min: per ? 0 : field.min ?? null, max: bound(field.max), step: field.step ?? 1,
                placeholder: field.placeholder || null, style: { width: field.kind === "seed" ? "72px" : "80px" } });
            // D10: a UMAP with no seed says so, quietly, beside the field.
            const warn = field.warn_empty ? h("span.sm-form-help.sm-seed-warn", { hidden: value !== null && value !== undefined && value !== "" }, field.warn_empty) : null;
            const unit = field.unit ? h("span.sm-form-unit", null, unitText(field, ctx)) : null;
            input.addEventListener("input", () => {
                if (warn) warn.hidden = input.value !== "";
            });
            input.addEventListener("change", () => {
                if (warn) warn.hidden = input.value !== "";
                set(input.value === "" ? null : per ? inPx(input.value, per) : Number(input.value), true);
            });
            return h("div.sm-form-control", null, input, unit, warn);
        }
        case "label": {
            // Filled with the name the run will use (unique among the data's
            // columns), so the result's name is never a surprise; typing over
            // it keeps the typed name, and clearing it goes back to the default.
            // The default follows the settings (tools.auto_label): changing one updates the field
            // while it holds the default (scimapWorkspace.js refreshDefaultLabel).
            const fallback = ctx.defaultLabel(cell) || "";
            // A mono chip as wide as the name (CSS `field-sizing`), within bounds.
            const input = h("input.sm-input.is-mono.sm-label-input", { "aria-label": field.label, value: values.label || fallback,
                placeholder: fallback, spellcheck: "false",
                "data-cell": cell.id, "data-fallback": fallback });
            input.classList.toggle("is-default", !values.label);
            input.addEventListener("change", () => {
                const v = input.value.trim();
                const now = input.dataset.fallback || fallback;
                if (!v) input.value = now;
                const automatic = !v || v === now || v === fallback;
                input.classList.toggle("is-default", automatic);
                set(automatic ? null : v, true);
            });
            return input;
        }
        case "column": {
            const choices = (cell.choices && cell.choices[field.name]) || [];
            // A chosen or pinned column the data no longer holds is shown as
            // it is, never swapped for another (QA-DATA-11).
            const bad = (cell.invalid || []).find((i) => i.field === field.name);
            if (!choices.length && !bad) return h("span.sm-form-help", null, field.empty || "Nothing to choose yet");
            const fallback = (cell.choice_defaults && cell.choice_defaults[field.name]) || choices[choices.length - 1];
            const current = bad ? bad.value : value && choices.includes(value) ? value
                : (field.optional ? ((cell.confirm && cell.confirm[field.name]) || (field.name === "replicate" && cell.counts) || "") : fallback);
            const items = (field.optional && !(field.name === "replicate" && cell.counts) ? [{ value: "", label: field.placeholder || "Automatic" }] : [])
                .concat(bad ? [{ value: bad.value, label: bad.value + " (gone)" }] : [])
                .concat(choices.map((c) => ({ value: c, label: (cell.choice_names || {})[c]
                    || ((cell.from_file || []).includes(c) ? c + " · from the file" : c) })));
            const pick = pickField(field.label, items, current, (v) => set(v || null, true));
            const pinned = (cell.pinned || []).includes(field.name) && !bad;
            if (!bad && !pinned) return pick;
            // Beside the picker in the field's own row (an extra wrapper would
            // drop the picker below the label's first line).
            return [pick,
                bad ? h("span.sm-form-help.is-bad.sm-field-error", { role: "alert" }, bad.reason)
                    : h("span.sm-form-help.sm-pin-note", { "data-tooltip": "Chosen at the first run; later columns do not change it" }, "Default")];
        }
        case "representation": {
            // The marker values, or a Batch correction's representation (tools.use_choices). A kept choice the
            // data no longer holds is shown as it is, with the reason (QA-DATA-11).
            const choices = (cell.choices && cell.choices[field.name]) || [];
            const bad = (cell.invalid || []).find((i) => i.field === field.name);
            // A correction in words, never its key: "Harmony-corrected values", with its batch column only when
            // two corrections share a method ("Harmony-corrected values · slide").
            const parts = (c) => /^integrate_([A-Za-z]+)_(.+)$/.exec(c);
            const methods = choices.map((c) => (parts(c) || [])[1]).filter(Boolean);
            const name = (c) => {
                if (c === "expression") return "Marker values (uncorrected)";
                const m = parts(c);
                if (!m) return c + " (corrected)";
                const method = { harmony: "Harmony", combat: "ComBat" }[m[1].toLowerCase()] || m[1];
                const shared = methods.filter((x) => x === m[1]).length > 1;
                return method + "-corrected values" + (shared ? " · " + m[2] : "");
            };
            const items = [{ value: "", label: "Automatic" }]
                .concat(bad ? [{ value: bad.value, label: bad.value + " (gone)" }] : [])
                .concat(choices.map((c) => ({ value: c, label: name(c) })));
            const current = bad ? bad.value : value && (choices.includes(value) || value === "expression") ? value : "";
            const pick = pickField(field.label, items, current, (v) => set(v || null, true));
            const pinned = (cell.pinned || []).includes(field.name) && !bad;
            if (!bad && !pinned) return pick;
            return [pick,
                bad ? h("span.sm-form-help.is-bad.sm-field-error", { role: "alert" }, bad.reason)
                    : h("span.sm-form-help.sm-pin-note", { "data-tooltip": "Chosen at the first run; a later correction does not change it" }, "Default")];
        }
        case "layer": {
            const layers = (ctx.work && ctx.work.layers) || [];
            const label = (l) => l === "raw" ? "raw (originals, logged on the fly)" : l === "log" ? "log (log1p values)" : l === "X" ? "X" + (ctx.work.x_logged ? " (logged)" : " (logged on the fly)") : l;
            const items = [{ value: "", label: "Automatic" }].concat(layers.map((l) => ({ value: l, label: label(l) })));
            return pickField(field.label, items, value && layers.includes(value) ? value : "", (v) => set(v || null, true));
        }
        case "markers":
            return markersControl(field, cell, ctx, values, set);
        case "channels":
            return channelsControl(field, cell, ctx, values, set);
        case "category":
        case "categories":
        case "columns":
            return categoryControl(field, cell, ctx, values, set);
        case "toggle": {
            const sw = window.ScimapUi.toggle({ on: Boolean(value), label: field.label, onChange: (on) => set(on, true) });
            return sw.node;
        }
        case "text": {
            const input = h("input.sm-input", { type: "text", "aria-label": field.label, value: value || "",
                placeholder: field.placeholder || "", style: { width: field.wide ? "min(420px, 100%)" : "200px" }, spellcheck: "false" });
            input.addEventListener("change", () => set(input.value.trim() || null, true));
            typed(input);
            return input;
        }
        case "code":
            return codeField(field, value, set, exampleFor(field, cell, ctx));
        case "function":
            return window.ScimapFunction.pick(field, cell, ctx, value, (v) => set(v, true));
        case "select":
            return pickField(field.label, (field.default === null ? [{ value: "", label: "Automatic" }] : [])
                .concat(field.choices.map(([v, text]) => ({ value: v, label: text }))), value ?? "", (v) => set(v === "" ? null : v, true));
        case "literal": {
            const input = h("input.sm-input.is-mono", { type: "text", "aria-label": field.label, spellcheck: "false", style: { width: "200px" },
                value: value === null || value === undefined ? "" : typeof value === "string" ? value : JSON.stringify(value),
                placeholder: field.placeholder || "Automatic" });
            input.addEventListener("change", () => set(input.value.trim() || null, true));
            typed(input);
            return input;
        }
        default:
            return null;
        }
    }

    /** The example code on this data's own labels: the cell types, names or clusters made last on the data the step reads. */
    function exampleFor(field, cell, ctx) {
        const text = field.placeholder || "";
        if (!text.includes('"phenotype"')) return { text, runs: !!text };
        const made = ((ctx.nb || {}).cells || []).filter((c) => ["celltypes", "name_groups", "cluster"].includes(c.tool)
            && (c.data_id || "main") === (cell.data_id || "main")).map((c) => ((shownRun(c) || {}).effective || {}).label).filter(Boolean);
        return made.length ? { text: text.replaceAll('"phenotype"', JSON.stringify(made[made.length - 1])), runs: true } : { text, runs: false };
    }

    /** Lines of Python, numbered as an error names them (Custom plot). Tab indents; Escape, then Tab, leaves. */
    function codeField(field, value, set, example) {
        const area = h("textarea.sm-adv-text", { spellcheck: "false", autocapitalize: "off", autocomplete: "off", wrap: "off",
            "aria-label": field.label, placeholder: example.text });
        area.value = value || "";
        // The example draws on this data as it stands: one click puts it in, to run or to change.
        const use = example.runs ? h("button.sm-btn-link.sm-code-use", { type: "button", onclick: () => {
            area.value = example.text;
            area.dispatchEvent(new Event("input"));
            keep(true);
            area.focus();
        } }, "Start from this example") : null;
        const gutter = h("div.sm-adv-gutter", { "aria-hidden": "true" });
        let saved = area.value, timer = null, leaving = false;
        const lines = () => Math.max(6, (area.value || example.text).split("\n").length);
        const paint = () => {
            const n = lines();
            if (gutter.childElementCount !== n) gutter.replaceChildren(...Array.from({ length: n }, (_, i) => h("span", null, String(i + 1))));
            area.rows = Math.min(24, n);
            gutter.scrollTop = area.scrollTop;
            if (use) use.hidden = !!area.value;
        };
        const keep = (now) => { clearTimeout(timer); if (area.value !== saved) { saved = area.value; set(saved.trim() ? saved : null, now); } };
        area.addEventListener("scroll", () => { gutter.scrollTop = area.scrollTop; });
        area.addEventListener("input", () => { paint(); clearTimeout(timer); timer = setTimeout(() => keep(false), 500); });
        area.addEventListener("change", () => keep(true));
        area.addEventListener("keydown", (e) => {
            e.stopPropagation();
            if (e.key === "Escape") { leaving = true; return; }
            if (e.key === "Tab" && !e.shiftKey && !leaving) { e.preventDefault(); area.setRangeText("    ", area.selectionStart, area.selectionEnd, "end"); area.dispatchEvent(new Event("input")); }
            leaving = false;
        });
        paint();
        return h("div.sm-adv-editor.sm-code-editor", null, gutter, area, use);
    }

    /** The notebook's one dropdown (ScimapUi.pickList) for a single choice in a form. */
    function pickField(label, items, value, onChange) {
        const U = window.ScimapUi;
        const shown = (v) => { const it = items.find((x) => x.value === v); return it ? it.label : (v || "Automatic"); };
        const field = U.field({ label, onOpen: (anchor) => U.pickList(anchor, { title: label, noun: "choices", items, value,
            onChange: (v) => { value = v; show(); onChange(v); } }) });
        // Two results of one step share all but the end of their names: the closed field keeps that end in view.
        const cuts = U.apart(items.map((it) => it.label));
        const show = () => field.set(shown(value), 0, cuts[shown(value)]);
        show();
        field.node.classList.add("is-mono", "sm-form-pick");
        return field.node;
    }

    const isUm = (work) => (work.coordinate_unit || work.coordinates) === "um" || (work.spatial_scale || {}).unit === "um";

    /** Micrometres per pixel of a length kept in pixels; null when it is kept in µm, or the size is not known for
     *  every image (the server's units.per_px). */
    function umPerPx(ctx) {
        const work = (ctx && ctx.work) || {};
        return isUm(work) ? null : Number((work.spatial_scale || {}).microns_per_unit) || null;
    }

    /** A length kept in pixels as its field shows it, in µm ("10", "9.43"); and one typed in µm as it is kept. */
    const inUm = (px, per) => String(Number((Number(px) * per).toFixed(2)));
    const inPx = (um, per) => Number((Number(um) / per).toPrecision(6));

    /** A distance field's unit: µm when the positions are in µm or the size of a pixel is known, else pixels; never
     *  the field's static "px" (BEGINNER-R5-02). */
    function unitText(field, ctx) {
        if (field.unit !== "px") return field.unit;
        return isUm((ctx && ctx.work) || {}) || umPerPx(ctx) ? "µm" : "px";
    }

    // The nuclear stains a step leaves out by default: the server's list (whole names, imaging only), so a
    // gene such as DNAAF1 is never one (BEGINNER-R5-07).
    const stainsOf = (ctx) => new Set(((ctx && ctx.work) || {}).stains || []);

    /** The values a `category` / `categories` field offers: the labels of the column another field of the
     *  form reads (`of`, its value or the column it defaults to), or the markers (`of: "@markers"`,
     *  nuclear stains left out). */
    function categoryItems(field, cell, ctx, values) {
        const work = ctx.work || {};
        // Several columns (Survival's Adjusted for), the ones the server offers.
        if (field.kind === "columns") {
            // Never one the step already reads as something else: the outcome, the follow-up time, the event, the groups, the patient.
            const taken = ["outcome", "time", "event", "group", "replicate", "by", "pair", "patient"].map((n) => values[n] || (cell.choice_defaults || {})[n]);
            return ((cell.choices || {})[field.name] || []).map(String).filter((c) => !taken.includes(c));
        }
        if (field.of === "@markers") {
            const stains = stainsOf(ctx);
            return (work.markers || []).map(String).filter((m) => !stains.has(m));
        }
        const of = field.of === "@result" ? "result" : field.of;
        const choices = (cell.choices || {})[of] || [];
        const read = values[of] || (cell.choice_defaults || {})[of] || choices[choices.length - 1];
        // `@result`: the cell types a spatial step holds pairs of.
        if (field.of === "@result") {
            const held = (cell.pair_kinds || {})[read] || [];
            return ((Array.isArray(held) ? held : held[field.side]) || []).map(String);
        }
        const info = (work.columns || []).find((c) => c.name === read);
        return ((cell.column_values || {})[read] || (info && info.categories) || []).map(String);
    }

    /** What a step cannot run without and does not have yet, in words ("Choose two or more cell types"), or "".
     *  A field that has nothing to offer is left to the server, which says why. */
    function needs(cell, ctx, now) {
        const short = needsField(cell, ctx, now);
        return short ? short.need_text : "";
    }

    /** The setting itself, or undefined. */
    function needsField(cell, ctx, now) {
        if (cell.tool === "function" && !ctx.unfolded && window.ScimapFunction) {
            const own = window.ScimapFunction.unfold(cell, ctx);
            return needsField(own.cell, own.ctx, now);
        }
        const fields = ((ctx.tools || {})[cell.tool] || {}).fields || [];
        const values = now || cell.params || {};
        return fields.find((f) => {
            if (!f.need || !visible(f, values, fields, cell, ctx)) return false;
            if (f.kind !== "categories" && f.kind !== "columns") {
                if (f.kind === "column" && !((cell.choices || {})[f.name] || []).length) return false;
                const v = values[f.name] ?? f.default ?? (cell.choice_defaults || {})[f.name];
                return v === null || v === undefined || v === "" || (Array.isArray(v) && !v.length);
            }
            const items = categoryItems(f, cell, ctx, values);
            const kept = [].concat(values[f.name] || []).map(String).filter((v) => items.includes(v));
            return items.length && kept.length < f.need;
        });
    }

    /** The open form of a step looks again at whether it can run, a setting having changed. */
    function recheck(cell, ctx) {
        const local = ctx.local && ctx.local(cell.id);
        if (local && local.recheck) local.recheck();
    }

    /** One label of a column (Hotspots' cell type), or several (Proximity score's cell types). */
    function categoryControl(field, cell, ctx, values, set) {
        const items = categoryItems(field, cell, ctx, values);
        const value = values[field.name];
        if (!items.length) return h("span.sm-form-help", null, field.empty || "Nothing to choose yet");
        if (field.kind === "category") {
            // A saved label the column does not hold is shown as it is, never as unset: the run would still use it.
            const gone = field.optional && value && !items.includes(String(value));
            const list = (field.optional ? [{ value: "", label: field.placeholder || "Automatic" }] : [])
                .concat(gone ? [{ value: String(value), label: value + " (not in the column)" }] : [])
                .concat(items.map((c) => ({ value: c, label: c })));
            const current = value && (gone || items.includes(String(value))) ? String(value) : (field.optional ? "" : items[0]);
            return pickField(field.label, list, current, (v) => set(v || null, true));
        }
        const kept = () => { const v = values[field.name]; return Array.isArray(v) ? v : v ? [v] : []; };
        // `first`: the first in order is read until one is chosen, and said here (Fold change's From).
        const picked = () => {
            const own = kept().map(String).filter((v) => items.includes(v));
            return own.length || !field.first ? own
                : items.filter((v) => ![].concat(values.to || []).map(String).includes(v)).slice(0, 1);
        };
        const said = (list) => list.length ? list.join(", ") : field.placeholder || "None chosen";
        const summary = h("span.sm-form-value", null, said(picked()));
        let changed = false;
        const choose = button("Choose", { class: "sm-btn-sm",
            onclick: (e) => window.ScimapUi.pickList(e.currentTarget, {
                title: field.label, noun: field.noun || "choices", multiple: true, allowEmpty: true, items, value: picked(),
                onChange: (picked) => {
                    changed = true;
                    const kept = items.filter((c) => picked.includes(c));
                    summary.textContent = said(kept);
                    set(kept.length ? kept : null, true);
                },
                onClose: () => { if (changed) ctx.rerender(cell.id); },
            }),
        });
        return h("div.sm-form-control", null, summary, choose);
    }

    /** A few channels chosen in channel order (Check quality's nuclear stain of each cycle): Automatic until one
     *  is chosen, then the names. Choices from the server (`cell.choices`), stains moved beside the markers included. */
    function channelsControl(field, cell, ctx, values, set) {
        const all = (cell.choices || {})[field.name] || [];
        const chosen = values[field.name] || [];
        const said = (list) => list.length ? list.join(", ") : "Automatic";
        const summary = h("span.sm-form-value", null, said(chosen));
        let changed = false;
        const choose = button("Choose", { class: "sm-btn-sm", disabled: !all.length,
            onclick: (e) => window.ScimapUi.pickList(e.currentTarget, {
                title: field.label, noun: "channels", multiple: true, allowEmpty: true, items: all, value: chosen,
                onChange: (picked) => {
                    changed = true;
                    const ordered = all.filter((c) => picked.includes(c));
                    set(ordered.length ? ordered : null, true);
                    summary.textContent = said(ordered);
                },
                onClose: () => { if (changed) ctx.rerender(cell.id); },
            }),
        });
        const clear = chosen.length ? button("Automatic", { class: "sm-btn-sm", kind: "quiet", onclick: () => {
            set(null, true);
            ctx.rerender(cell.id);
        } }) : null;
        return h("div.sm-form-control", null, summary, choose, clear);
    }

    function markersControl(field, cell, ctx, values, set) {
        const all = (ctx.work && ctx.work.markers) || [];
        const stains = stainsOf(ctx);
        const chosen = values[field.name] && values[field.name].length ? values[field.name]
            // Markers the step waits for: none until some are chosen, never "every one".
            : field.need ? [] : all.filter((m) => !stains.has(m));
        const left = all.length - chosen.length;
        const said = (k) => k + " of " + all.length + " selected";
        const summary = h("span.sm-form-value", null, field.need && !chosen.length ? field.placeholder : said(chosen.length));
        const out = all.filter((m) => !chosen.includes(m));
        // What is left out, after Choose; nothing when every marker is in ("11 of 11 selected" says it).
        const byHand = Boolean(values[field.name] && values[field.name].length);
        // Clustering and UMAP on a Batch correction read the markers it was made on, whatever this field held.
        const fix = cell.correction;
        if (fix && !byHand && !fix.unused) {
            summary.textContent = said(fix.markers ? fix.markers.length : chosen.length);
            return h("div.sm-form-control", null, summary, h("span.sm-form-help", null, "chosen in Batch correction"));
        }
        const words = field.need ? "" : fix && fix.unused ? "Not batch corrected: choose the markers in Batch correction instead"
            : byHand ? (out.length && out.length <= 3 ? out.join(", ") + " left out" : "chosen by hand")
            : (left ? (out.length <= 3 ? out.join(", ") + " left out" : "nuclear and background channels left out") : "");
        const note = words ? h("span.sm-form-help", null, words) : null;
        // The notebook's one list picker: it applies as it changes, and the
        // step is drawn again once it closes.
        let changed = false;
        const choose = button("Choose", { class: "sm-btn-sm",
            onclick: (e) => ctx.chooseMarkers(e.currentTarget, all, chosen, (picked) => {
                changed = true;
                set(field.need ? (picked.length ? picked : null) : picked.length === all.filter((m) => !stains.has(m)).length &&
                    picked.every((m) => !stains.has(m)) ? null : picked, true);
                summary.textContent = field.need && !picked.length ? field.placeholder : said(picked.length);
            }, () => { if (changed) ctx.rerender(cell.id); }),
        });
        return h("div.sm-form-control", null, summary, choose, note);
    }

    // C8 (UX-R2-03): every field's help is drawn, segmented ones included,
    // and tied to its control (aria-describedby). C9: an automatic value says
    // what it resolves to and where that comes from (`cell.auto`).
    function faceValue(f, v) {
        if (f.kind === "toggle") return v ? "on" : "off";
        if (f.kind === "segmented") { const c = (f.choices || []).find((x) => x[0] === v); return c ? c[1] : String(v); }
        return String(v);
    }

    /** A field's help on one line: its first sentence, cut with an ellipsis where the row is narrow, the whole text
     *  in its tooltip whenever any of it is not shown. The whole text stays the control's description. */
    function helpLine(id, text) {
        const whole = String(text);
        const first = (/^.+?[.;](?=\s|$)/.exec(whole) || [whole])[0].replace(/;$/, "");
        // A first sentence shown alone drops its full stop, as a caption does.
        const line = h("span.sm-form-help.is-line", { id, "data-tooltip": first.length < whole.length || whole.length > 60 ? whole : null },
            first.length < whole.length ? first.replace(/\.$/, "") : whole);
        if (first.length < whole.length) line.setAttribute("aria-label", whole);
        return line;
    }

    /** The Radius and Nearest notes for the value a field shows, in the server's words (tools.field_notes), from its
     *  `field_basis` {median, unit, per: µm per unit where the field is in µm}; null for a value that says nothing. */
    function fieldNote(name, value, basis) {
        // 1.6: tools.CELLS_AROUND.
        const per = Number(basis && basis.per) || null;
        const m = Number(basis && basis.median) * (per || 1), unit = per ? "µm" : basis && basis.unit;
        if (!(m > 0) || !unit || !(value > 0)) return null;
        if (name === "radius") {
            const around = Math.max(0, Math.round(1.6 * (value / m) * (value / m)));
            return value + " " + unit + " reaches about " + around.toLocaleString("en-US") + " cells around each; cells are "
                + m.toFixed(per && m < 10 ? 1 : 0) + " " + unit + " apart here (median nearest cell).";
        }
        if (name === "knn") {
            const k = Math.trunc(value);
            return "The " + k + " nearest cells reach about " + (m * Math.sqrt(k / 1.6)).toFixed(0) + " " + unit + " here.";
        }
        return null;
    }

    function fieldRow(f, cell, ctx, values, refresh) {
        const id = "sm-help-" + cell.id + "-" + f.name;
        const auto = cell.auto && cell.auto[f.name] && (values[f.name] === undefined || values[f.name] === null || values[f.name] === "")
            ? h("span.sm-form-help.sm-auto-note", { "data-auto": f.name }, cell.auto[f.name]) : null;
        // What the value means in this data (a radius in cells), else the field's own help (PR-6). One line beside
        // the control (owner, 2026-12-06): its first sentence, the whole of it on hover.
        // A segmented field says what the choice made does, and changes with it (owner 2026-12-16).
        const current = values[f.name] ?? f.default;
        const chosen = f.choice_help && f.choice_help[String(current)];
        // A form drawn again before the server answered (More settings opened) has the note of the value typed, not the
        // value before it.
        const typed = values[f.name] ?? "", note = cell.field_notes && cell.field_notes[f.name];
        const per = f.unit === "px" && cell.field_basis && cell.field_basis.per;
        const said = (note && typed !== "" && fieldNote(f.name, Number(per ? inUm(typed, per) : typed), cell.field_basis)) || note || chosen || f.help;
        // An automatic value already says what it resolves to; help that only explains "Automatic" again would
        // sit beside it saying the same thing twice (2026-12-23).
        let help = said && !(auto && /^Automatic\b/.test(String(said))) ? helpLine(id, said) : null;
        const control = fieldControl(f, cell, ctx, values, refresh);
        if (help && cell.field_notes && cell.field_notes[f.name] && cell.field_basis) {
            // The note follows the value as it is typed (owner 2026-12-16): the server's words, worked out here.
            const input = [].concat(control).map((n) => n && (n.matches && n.matches("input") ? n : n.querySelector && n.querySelector("input")))
                .find(Boolean);
            if (input) input.addEventListener("input", () => {
                const text = fieldNote(f.name, Number(input.value), cell.field_basis);
                if (!text) return;
                const next = helpLine(id, text);
                help.replaceWith(next);
                help = next;
            });
        }
        if (help) [].concat(control).forEach((n) => {
            if (!n || !n.setAttribute) return;
            const target = n.matches && n.matches("[role=radiogroup], input, button") ? n : n.querySelector && n.querySelector("[role=radiogroup], input, button");
            if (target) target.setAttribute("aria-describedby", id);
        });
        return [h("span.sm-form-label", null, f.label),
            h("div.sm-form-control", { "data-guide": "field:" + f.name }, control, auto, help)];
    }

    function form(cell, ctx, opts) {
        // A SCIMAP Pro function's settings are its own (scimapFunction.js): the same form, over that function's fields.
        if (cell.tool === "function" && window.ScimapFunction) {
            const own = window.ScimapFunction.unfold(cell, ctx);
            cell = own.cell;
            ctx = own.ctx;
        }
        const tool = ctx.tools[cell.tool];
        const local = ctx.local(cell.id);
        const values = Object.assign({}, cell.params || {});
        const wrap = h("div");
        // "More settings" and "Advanced" share one line (owner, 2026-12-06): the More settings fold lives in a
        // slot beside the Advanced box, and `.sm-folds` lays both toggles on one row, their bodies below.
        const moreSlot = h("div.sm-more-slot");
        const refresh = () => {
            wrap.innerHTML = "";
            moreSlot.innerHTML = "";
            const parts = build();
            const more = parts.find((p) => p && p.classList && p.classList.contains("sm-more-wrap"));
            wrap.append(...parts.filter((p) => p !== more));
            if (more) moreSlot.append(more);
        };
        const build = () => {
            const common = tool.fields.filter((f) => !f.group && !["mapping", "groups", "rules"].includes(f.kind) && visible(f, values, tool.fields, cell, ctx));
            const advanced = tool.fields.filter((f) => f.group === "advanced" && visible(f, values, tool.fields, cell, ctx));
            const out = [];
            // WP29 (D12, QA-R5-09): an image with no pixel size is asked for here, once; cells without a
            // position are said to be left out of this step.
            if (cell.pixel_ask || cell.unplaced) {
                // A compact strip like the step's other notes, its action a small button at its right.
                out.push(h("div.sm-units-note", { role: "note" },
                    h("span.sm-units-text", null, cell.pixel_ask || "",
                        cell.unplaced ? (cell.pixel_ask ? " · " : "") + cell.unplaced + "." : ""),
                    // Set in place (scimapPixel.js), no trip to Prepare.
                    cell.pixel_ask ? button("Set pixel size", { class: "sm-btn-sm", onclick: (e) => window.ScimapPixel
                        ? window.ScimapPixel.open(e.currentTarget, cell, ctx)
                        : ctx.ws && ctx.ws.openSetup && ctx.ws.openSetup("columns") }) : null));
            }
            if (cell.tool === "quality") out.push(qualityPlan(cell, ctx));
            if (tool.fields.some((f) => f.kind === "rules")) out.push(rulesEditor(cell, ctx, values));
            if (common.length) {
                out.push(h("div.sm-form", null, common.map((f) => fieldRow(f, cell, ctx, values, refresh))));
            }
            if (advanced.length) {
                // The less-used fields fold under "More settings", closed until
                // opened (and open again on a redraw once opened): a beginner
                // sees the few that matter. "Advanced" is still the free-form
                // box below, for anything the form does not ask.
                const body = h("div.sm-form.sm-more-body", { hidden: !local.more }, advanced.map((f) => fieldRow(f, cell, ctx, values, refresh)));
                // C9 (PRINCIPLES-25): a folded setting that differs from its
                // own default (a new-step default such as flagging edge
                // cells, or 20 distance shuffles) is said on the card face:
                // on the toggle itself, which opens it.
                const set = advanced.filter((f) => !["label", "markers", "layer"].includes(f.kind) &&
                    values[f.name] !== undefined && values[f.name] !== null && values[f.name] !== "" && values[f.name] !== f.default);
                const per = umPerPx(ctx);
                const said = set.map((f) => f.label + ": " + (f.unit === "px" && Number.isFinite(Number(values[f.name]))
                    ? (per ? inUm(values[f.name], per) : values[f.name]) + " " + unitText(f, ctx) : faceValue(f, values[f.name]))).join(" · ");
                const face = set.length ? h("span.sm-face-set", { role: "note", "data-tooltip": said.length > 40 ? said : null }, said) : null;
                if (face) face.hidden = Boolean(local.more);
                const toggle = h("button.sm-more", { type: "button", "aria-expanded": String(Boolean(local.more)),
                    "aria-label": "More settings, " + advanced.length,
                    onclick: () => {
                        local.more = !local.more;
                        body.hidden = !local.more;
                        if (face) face.hidden = local.more;
                        toggle.setAttribute("aria-expanded", String(local.more));
                    } }, icon("chevR", "xs"), h("span", null, "More settings"),
                h("span.sm-more-count", null, String(advanced.length)), face);
                out.push(h("div.sm-more-wrap", null, toggle, body));
            }
            return out;
        };
        refresh();
        const tool0 = ctx.tools[cell.tool] || {};
        const run = runButton(cell.run ? "Run as v" + (cell.next_version || 2) : actionLabel(tool0), () => ctx.run(cell.id));
        const row = stepBar(cell, ctx, Object.assign({ primary: run, hint: costText(cell) }, opts));
        const blocked = (said) => {
            const wrong = said || ((cell.invalid || []).length ? "Choose another column first" : null);
            // Something still to choose is no mistake: said in the hint's own gray.
            const text = wrong || needs(cell, ctx, values) || null;
            const hint = row.querySelector(".sm-hint");
            run.disabled = !!text;
            // Which setting, for the shimmer that shows where to go next (scimapCue.js).
            row.dataset.needs = (!wrong && text && (needsField(cell, ctx, values) || {}).name) || "";
            if (hint) {
                hint.textContent = text || (opts && opts.hint) || costText(cell);
                hint.classList.toggle("is-bad", !!wrong);
            }
        };
        local.recheck = () => blocked(window.ScimapAdvanced ? window.ScimapAdvanced.blockedText(cell, ctx) : null);
        // Code has every argument already.
        const adv = window.ScimapAdvanced && !["custom_plot", "python"].includes(cell.tool) ? window.ScimapAdvanced.box(cell, ctx, blocked) : null;
        if (window.ScimapAdvanced) setTimeout(() => blocked(window.ScimapAdvanced.blockedText(cell, ctx)), 0);
        else if ((cell.invalid || []).length || needs(cell, ctx)) blocked(null);
        // Owner, 2026-12-06: More settings, Advanced and Reset defaults on one line, the reset a quiet text action
        // at its right; each opened body full width below.
        const reset = h("button.sm-folds-reset", { type: "button", "data-tooltip": "Every setting back to its default",
            onclick: () => ctx.op({ op: "reset_params", id: cell.id }) }, "Reset defaults");
        return [wrap, h("div.sm-folds", null, moreSlot, adv, reset), row];
    }

    /** BEGINNER-03: a step on wider data than the latest filter says so, with
     *  the way onto the filtered data. A step with a result on show says it
     *  in its unit line instead (QA-R5-12, `scopeInUnit`). */
    function scopeNote(cell, ctx) {
        const note = cell.scope_note;
        if (!note || shownResult(cell)) return null;
        return h("div.sm-scope-note", { role: "note" }, h("span.sm-dot"),
            h("span.sm-banner-text", null, note.text), scopeSwitch(cell, ctx, note));
    }

    /** The one click onto the filtered data: switch to it, or (QA-R5-12, no
     *  leave-out yet) add Check quality's leave-out, run it, and move this
     *  step onto what it makes. */
    function scopeSwitch(cell, ctx, note) {
        if (!note.data_id && note.review && window.ScimapQc) {
            // No reviewed subset yet: the QC review decides what leaves, and Apply switches this step to it.
            return button("Review flagged cells", { class: "sm-btn-sm", icon: "shield", onclick: (e) =>
                window.ScimapQc.open(ctx.ws, note.review, { origin: e.currentTarget, switch: [cell.id] }) });
        }
        return button("Use " + (note.name || "the filtered data"), { class: "sm-btn-sm", onclick: async () => {
            if (note.data_id) {
                ctx.op({ op: "set_data", id: cell.id, data_id: note.data_id });
                return;
            }
            const made = note.leave_out;
            if (!made) return;
            const answer = await ctx.op({ op: "add_cell", tool: made.tool, params: made.params,
                                          after: made.after, switch: [cell.id] });
            const id = answer && answer.created && answer.created[0];
            if (id) ctx.run(id);
        } });
    }

    /** The scope note as the unit line says it: "includes 7,352 flagged cells". */
    function scopeWords(note) {
        const text = String((note && note.text) || "").replace(/\.$/, "");
        return text ? text.charAt(0).toLowerCase() + text.slice(1) : "";
    }

    /** A step whose result is on show (its unit line carries the scope note). */
    function shownResult(cell) {
        return !!(cell.run && cell.run.status === "done" && ["done", "outdated", "not_verified"].includes(cell.state));
    }

    /** QA-STATE-03: a run Plexora was closed during, and what was put back. */
    function interruptedNote(cell, ctx) {
        const note = cell.interrupted;
        if (!note) return null;
        return h("div.sm-scope-note", { role: "note" }, h("span.sm-dot"),
            h("span.sm-banner-text", null, note.message),
            button("OK", { class: "sm-btn-sm",
                onclick: () => ctx.op({ op: "dismiss_interrupted", id: cell.id }) }));
    }

    // -- the footer: one per step, in every state (owner, 2026-12-06) --------------------------------------------

    /** What the primary says: the tool's own words from the server (tools.run_label, "Run clustering",
     *  "Generate UMAP"), else "Run" and its name. */
    function actionLabel(tool) {
        if (tool && tool.run_label) return tool.run_label;
        const name = String((tool && tool.name) || "").trim();
        if (!name) return "Run";
        return "Run " + (name.length > 1 && name[1] === name[1].toUpperCase() && /[A-Z]/.test(name[1]) ? name : name[0].toLowerCase() + name.slice(1));
    }

    /** The footer's primary: solid ink, a play mark, the tool's words. `data-run` is how the page and the guide
     *  find the button a run starts from. */
    function runButton(label, onclick, opts) {
        const b = button(label, Object.assign({ kind: "primary", icon: "play", onclick }, opts || {}));
        b.setAttribute("data-run", "");
        return b;
    }

    /** Every step's one footer. Left, in a guided analysis only: the step's number, a thin bar of the required
     *  steps done and, until the step is done, the step after it or "Last step" (the Next block, or Finish
     *  analysis, under a finished step says the rest). Right: why the run cannot start (`hint`), the quiet actions, Skip step (guided, not yet resolved)
     *  and the primary. `o.next === false` / `o.skip === false` leave those out. */
    function stepBar(cell, ctx, o) {
        const opts = o || {};
        const info = ctx.stepInfo ? ctx.stepInfo(cell) : null;
        let where = null;
        if (info) {
            const share = Math.max(0, Math.min(1, (info.done || 0) / Math.max(1, info.of || 1)));
            where = h("div.sm-stepbar-where", null,
                h("span.sm-stepbar-step", null, "Guide " + info.index + " of " + info.total),
                info.next && opts.next !== false ? h("span.sm-stepbar-next", { "data-tooltip": "The step after this one" },
                    "Next: " + info.next) : null,
                !info.next && info.last && opts.next !== false ? h("span.sm-stepbar-next", { "data-tooltip": "Finish analysis comes after it" },
                    "Last step") : null,
                h("span.sm-stepbar-track", { role: "progressbar", "aria-label": "Required steps done",
                    "aria-valuemin": "0", "aria-valuemax": String(info.of || 0), "aria-valuenow": String(Math.min(info.done || 0, info.of || 0)),
                    "data-tooltip": (info.done || 0) + " of " + (info.of || 0) + " required steps done" },
                h("span.sm-stepbar-fill", { style: { width: (100 * share).toFixed(1) + "%" } })));
        }
        const skip = info && info.skip && opts.skip !== false && cell.state !== "running"
            ? h("button.sm-stepbar-skip", { type: "button", "data-tooltip": "Undo from the step list", onclick: () => info.skip() }, "Skip step")
            : null;
        return h("div.sm-run-row.sm-stepbar" + (info ? ".is-guided" : ""), null, where, h("span.sm-spacer"),
            h("span.sm-hint", null, opts.hint || ""), opts.quiet || null, skip, opts.primary || null);
    }

    /** View in tissue, one control across the notebook (owner, 2026-12-06): an outlined button with the image mark,
     *  28px, in normal ink. The embedding's bar and its cell card draw the same (`.sm-view-tissue`). */
    function viewTissueButton(onclick, opts) {
        return button(window.ScimapKit.VIEW_IN_TISSUE, Object.assign({ icon: "image", class: "sm-view-tissue", onclick }, opts || {}));
    }

    /** A finished step's footer, at the bottom of the card under its result: View in tissue is its main action,
     *  outlined and last; Rerun quiet beside it. When a data setting changed under the result Rerun is the primary
     *  and View in tissue stays outlined before it. An out-of-date result's banner holds its own way on, so Rerun is
     *  left out. `o.quiet`: the step's own quiet actions, first (Regions' Edit ROIs). */
    function doneBar(cell, ctx, o) {
        const viewable = canView(cell, ctx);
        const view = viewTissueButton(() => ctx.viewInViewer(cell.id, imageBody()));
        view.title = viewable.ok ? window.ScimapKit.VIEW_IN_TISSUE : viewable.why;
        if (!viewable.ok) view.disabled = true;
        const dataMoved = cell.state === "outdated" && cell.stale && cell.stale.kind === "data";
        const banner = cell.state === "outdated" && cell.stale && !dataMoved;
        const again = banner || cell.state === "running" ? null
            : runButton("Rerun", () => ctx.run(cell.id), { kind: dataMoved ? "primary" : "quiet", icon: "refresh" });
        if (again) again.setAttribute("data-tooltip", "Run this step again as a new version");
        const own = (o && o.quiet) || [];
        if (cell.tool === "custom_plot" && again) return stepBar(cell, ctx, { quiet: own, primary: again, next: false });
        if (again && dataMoved) return stepBar(cell, ctx, { quiet: own.concat([view]), primary: again, next: false });
        return stepBar(cell, ctx, { quiet: own.concat(again ? [again] : []), primary: view, next: false });
    }

    /** A setup step's primary that opens a sheet or a page rather than starting a run (Prepare data, Add ROIs,
     *  Open in Subsets): solid ink like a run's, without `data-run`, and marked so "Starting…" never lands on it. */
    function opensButton(label, onclick, opts) {
        const b = button(label, Object.assign({ kind: "primary", icon: "chevR", onclick }, opts || {}));
        b.setAttribute("data-opens", "");
        return b;
    }

    /** A running step's footer: Stop, and the primary saying so. */
    function runningBar(cell, ctx) {
        const tool = ctx.tools[cell.tool] || {};
        const stop = button("Stop", { kind: "quiet", icon: "stop", onclick: () => ctx.cancel(cell.id) });
        stop.setAttribute("data-tooltip", "Stops after the current stage. Earlier results stay as they are.");
        const busy = button(null, { kind: "primary", class: "is-running", disabled: true });
        busy.append(h("span.sm-spin"), h("span", null, "Running…"));
        busy.setAttribute("aria-label", actionLabel(tool) + ": running");
        return stepBar(cell, ctx, { quiet: [stop], primary: busy, next: false, skip: false });
    }

    // UX-20: no "where it runs" line for everyone. A run SCIMAP Pro expects
    // to take long says so before it starts (`cell.cost`, WP10 left).
    function costText(cell) {
        return (cell && cell.cost && cell.cost.text) || "";
    }

    // -- annotate / merge -------------------------------------------------------

    // The strip over an annotate or merge step: which clusters it names, an
    // arrow, and the new column it writes (named here, or the default).
    function configStrip(cell, ctx, source, choices) {
        const U = window.ScimapUi;
        const field = U.field({ label: "Groups to name", onOpen: (anchor) => U.pickList(anchor, {
            title: "Groups to name", noun: "columns", items: choices, value: source,
            onChange: (v) => {
                ctx.setParams(cell.id, { source: v, names: {}, groups: [] }, true);
                ctx.rerender(cell.id);
            } }) });
        field.set(source || "Choose groups");
        field.node.classList.add("is-mono");
        const own = ((cell.run || {}).effective || {}).label;
        const fallback = own || (source ? source + "_named" : "");
        const input = h("input.sm-ui-text-input", { type: "text", value: cell.params.label || "", placeholder: fallback,
            spellcheck: "false", autocomplete: "off", "aria-label": "Output column" });
        const wrap = h("label.sm-ui-text.is-mono", { "data-tooltip": "The new column. Empty: " + fallback }, input, icon("pen", "xs"));
        const save = () => {
            const v = input.value.trim();
            const bad = v && (!/^[A-Za-z_][A-Za-z0-9_.-]*$/.test(v) || v === source);
            wrap.classList.toggle("is-bad", Boolean(bad));
            wrap.setAttribute("data-tooltip", bad ? (v === source ? "Must differ from the groups it names" :
                "Letters, digits, _ . - ; starting with a letter") : "The new column. Empty: " + fallback);
            if (!bad && v !== (cell.params.label || "")) ctx.setParams(cell.id, { label: v });
        };
        input.addEventListener("change", save);
        input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); input.blur(); } });
        return h("div.sm-strip", null,
            h("span.sm-strip-label", null, icon("layers", "sm"), h("span", null, "Groups")),
            h("div.sm-strip-field", null, field.node),
            h("span.sm-strip-arrow", { "aria-hidden": "true" }, icon("back", "sm")),
            h("span.sm-strip-label", null, icon("tag", "sm"), h("span", null, "Output column")),
            h("div.sm-strip-field", null, wrap));
    }

    function mappingBody(cell, ctx) {
        const local = ctx.local(cell.id);
        const choices = (cell.choices && cell.choices.source) || [];
        const fallback = (cell.choice_defaults && cell.choice_defaults.source) || choices[0];
        const source = (cell.params.source && choices.includes(cell.params.source)) ? cell.params.source : fallback;
        const box = h("div.sm-annot");
        box.append(configStrip(cell, ctx, source, choices));
        const table = h("div.sm-annot-body", null, h("p.sm-annot-wait", null, "Reading " + (source || "") + "…"));
        box.append(table);
        // Save names is the step's footer's primary, as every step's run is.
        const save = runButton(actionLabel(ctx.tools[cell.tool]), () => ctx.run(cell.id));
        // Clear labels and Accept suggestions join the footer's quiet actions once the table is read (nameTable).
        local.nameActs = h("span.sm-stepbar-acts");
        local.nameSave = save;
        // The gray names are suggestions, not names: Save names waits for one, and says what to do.
        local.nameHint = h("span", null, "");
        save.disabled = true;
        const bar = stepBar(cell, ctx, { primary: save, quiet: [local.nameActs], hint: source ? local.nameHint : "Choose the groups to name first" });
        if (!source) {
            table.textContent = "";
            save.disabled = true;
            return [box, bar];
        }
        ctx.column(source, cell.id).then((summary) => {
            table.textContent = "";
            table.append(nameTable(cell, ctx, summary, local, source));
        }).catch((err) => { table.textContent = err.message; });
        return [box, bar];
    }

    // Suggestion tiers that name no cell type (tl.nameClusters): Unknown, a mixture, an artifact.
    const NO_TYPE_TIERS = new Set(["unknown", "mixed", "artifact"]);

    // Every label typed in this notebook's annotate steps: what a cell-type
    // field suggests, so one name is reused across clusters and steps.
    function knownLabels(ctx, names) {
        const seen = new Set();
        const add = (v) => { const t = String(v || "").trim(); if (t) seen.add(t); };
        Object.values(names).forEach(add);
        (ctx.nb.cells || []).forEach((c) => {
            if (c.tool === NAMES_TOOL) Object.values((c.params || {}).names || {}).forEach(add);
        });
        return Array.from(seen).sort((a, b) => a.localeCompare(b));
    }

    /** Each group's own name as the name offered for it, or null when the groups are numbers: "3", "Cluster 3". */
    function ownTypeNames(groups) {
        const words = groups.map((g) => String(g.id).trim()).filter((t) => !/^(unknown|conflict|unassigned|nan|none)$/i.test(t));
        const numbered = (t) => /^[^a-z]*$/i.test(t) || /^[a-z]+[ _-]*\d+$/i.test(t);
        if (!words.length || words.every(numbered)) return null;
        return new Map(words.map((t) => [t, { name: t.replace(/ \(likely\)$/, ""), tier: "high", own: true }]));
    }

    function nameTable(cell, ctx, summary, local, source) {
        const U = window.ScimapUi;
        const names = Object.assign({}, cell.params.names || {});
        const stored = summary.colors || {}, lookup = ctx.colorOf(source);
        const colorOf = (id, i) => stored[String(id)] || lookup(id, i);
        const groups = summary.groups || [];
        const limit = local.showAll ? groups.length : 12;
        const shown = groups.slice(0, limit);
        const producer = (ctx.nb.cells || []).find((c) => { const r = shownRun(c); return r && r.effective && r.effective.label === source; });
        const labeled = () => groups.filter((g) => String(names[g.id] || "").trim()).length;
        const paintProgress = () => {
            local.total = groups.length;
            if (local.ring) local.ring.set(labeled(), groups.length);
            if (local.ringText) local.ringText.textContent = labeled() + " / " + groups.length + " labeled";
            clear.disabled = !labeled() && !local.cleared;
            waitForName(labeled() > 0);
        };
        const waitForName = (named) => {
            if (local.nameSave) local.nameSave.disabled = !named;
            if (local.nameHint) local.nameHint.textContent = named ? "" : sure.length ? "Accept the suggestions or type a name" : "Type a name first";
        };
        const combos = [];
        // Clustering's suggested names (tl.nameClusters) live in the name field itself: the suggestion is its muted
        // placeholder, a check at its right (or Enter, Tab) fills it in, and its dropdown lists the top candidates
        // with their confidence above the notebook's labels. Nothing is filled without a click or a key.
        const N = U.names;
        const data = cell.data_id || "main";
        const nameOf = N && N.has(source, data) ? N.of(source, data) : null;
        // Groups that are cell types already (Cell types from gates, labels that came with the data): each is offered
        // its own name, a "(likely)" one its type's (owner, 2027-01-02: nothing could be accepted after it).
        const ownNames = nameOf ? null : ownTypeNames(groups);
        const offerOf = nameOf || (ownNames && ((id) => ownNames.get(String(id)) || null));
        const conf = (c) => (c === null || c === undefined ? null : Number(c).toFixed(2));
        const suggested = (rec) => {
            if (!rec || !rec.name) return [];
            if (rec.made || rec.own) return rec.tier === "unknown" ? [] : [{ value: rec.name, section: "Suggested", icon: "wand" }];
            const top = (rec.top || []).slice(0, 3);
            const named = !NO_TYPE_TIERS.has(rec.tier) && top.length;
            // A named suggestion is its first candidate as the tier says it ("T cell (likely)"); an Unknown, a
            // mixture or an artifact is none of them, and the field's placeholder says it.
            const out = (named ? [[rec.name, top[0][1]], ...top.slice(1)] : top)
                .map(([value, c]) => ({ value, aside: conf(c), section: "Suggested", icon: "wand" }));
            if (rec.note) out.push({ note: rec.note, section: "Suggested" });
            return out;
        };
        const statusOf = (row, g) => {
            const on = Boolean(String(names[g.id] || "").trim());
            row.classList.toggle("is-labeled", on);
            const st = row.querySelector(".sm-annot-status");
            st.querySelector(":scope > span").textContent = on ? "Labeled" : "Unlabeled";
        };
        // The preview opens and closes in place, never by redrawing the step: a redraw changed the page's height
        // for a moment and the page jumped. The clicked row stays where it was on screen, even when a preview
        // closing above it would pull it up.
        const togglePreview = (eye, row, g) => {
            const before = eye.getBoundingClientRect().top;
            const table = row.parentNode;
            const opening = local.preview !== g.id;
            if (table) table.querySelectorAll(".sm-annot-previewrow").forEach((n) => n.remove());
            if (table) table.querySelectorAll(".sm-annot-eye.is-on").forEach((b) => {
                b.classList.remove("is-on");
                b.setAttribute("aria-pressed", "false");
                b.setAttribute("data-tooltip", "Where " + b.dataset.group + " is in the tissue");
            });
            local.preview = opening ? g.id : null;
            if (opening) {
                row.after(previewRow(cell, ctx, local, producer, g));
                eye.classList.add("is-on");
                eye.setAttribute("aria-pressed", "true");
                eye.setAttribute("data-tooltip", "Hide the preview");
            }
            const drift = eye.getBoundingClientRect().top - before;
            if (drift) scrollParent(eye).scrollBy(0, drift);
        };
        /** One name given by hand: a suggested one taken, or another written (usage counts; never the name). */
        const countName = (taken) => window.PlexoraTelemetry?.use(taken ? "notebook.names.accept" : "notebook.names.set");
        // Neighborhoods are told apart by the cell types in them, not by their markers.
        const byType = Boolean(nameOf && groups.some((g) => (nameOf(g.id) || {}).made));
        const longIds = groups.some((g) => String(g.id).length > 6);
        const rows = shown.map((g, i) => {
            const made = byType ? ((nameOf(g.id) || {}).made || []) : null;
            const markers = made || (summary.top_markers || [])[groups.indexOf(g)] || [];
            const row = h("div.sm-annot-row", { role: "row" });
            const rec = offerOf ? offerOf(g.id) : null;
            const combo = U.combo({ value: names[g.id] || "", placeholder: "Enter a name", label: "Name for " + g.id,
                accept: rec && rec.name ? { value: rec.name, label: "Use the suggestion" } : null,
                suggest: () => {
                    const top = suggested(rec);
                    return top.concat(knownLabels(ctx, names).filter((v) => !top.some((t) => t.value === v)));
                },
                onInput: (v) => { names[g.id] = v; statusOf(row, g); paintProgress(); paintAccept(); },
                onCommit: () => {
                    const v = String(names[g.id] || "").trim();
                    if (v) countName(suggested(rec).some((t) => t.value === v));
                    ctx.setParams(cell.id, { names: Object.assign({}, names) });
                },
                onNav: (d) => { const next = combos[i + d]; if (next) next.focus(); } });
            combos.push(combo);
            const eye = h("button.sm-annot-eye" + (local.preview === g.id ? ".is-on" : ""), { type: "button",
                "data-group": String(g.id),
                "aria-pressed": String(local.preview === g.id), disabled: !producer || null,
                "data-tooltip": producer ? (local.preview === g.id ? "Hide the preview" : "Where " + g.id + " is in the tissue")
                    : "This column came with the data: no tissue map here",
                onclick: () => togglePreview(eye, row, g) }, icon("eye", "sm"));
            row.append(
                h("span.sm-annot-id", { role: "cell" }, h("span.sm-annot-dot", { style: { background: colorOf(g.id, groups.indexOf(g)) } }), h("b", null, g.id)),
                h("span.sm-annot-n", { role: "cell" }, n(g.count)),
                h("span.sm-annot-markers", { role: "cell" }, markers.slice(0, 3).map((m) => h("span.sm-marker-chip", null, m)),
                    markers.length ? null : h("span.sm-muted", null, "—"),
                    // WP30 (INTERPRETATION-R5-13): fewer than three set it apart, said rather than filled.
                    !byType && (summary.top_notes || [])[groups.indexOf(g)]
                        ? h("span.sm-annot-few.sm-muted", { "data-tooltip": summary.top_notes[groups.indexOf(g)] },
                            markers.length ? "only " + markers.length : "none") : null),
                h("span.sm-annot-label", { role: "cell" }, combo.node),
                h("span.sm-annot-preview", { role: "cell" }, eye),
                h("span.sm-annot-status", { role: "cell" }, h("i", { "aria-hidden": "true" }, icon("check", "xs")), h("span")));
            statusOf(row, g);
            const out = [row];
            if (local.preview === g.id && producer) out.push(previewRow(cell, ctx, local, producer, g));
            return out;
        });
        const head = h("div.sm-annot-row.is-head", { role: "row" },
            h("span", { role: "columnheader" }, icon("cluster", "xs"), "Group"),
            h("span.is-num", { role: "columnheader" }, icon("table", "xs"), "Cells"),
            h("span.sm-annot-markers", { role: "columnheader" }, icon("bars", "xs"), byType ? "Mostly" : "Top markers",
                h("span.sm-ui-info", { tabindex: "0", "data-tooltip": byType ? "The cell types it holds more of than the rest of the tissue"
                    : "Markers at least 1.5 times higher in the group than in the other groups" }, icon("info", "xs"))),
            h("span", { role: "columnheader" }, icon("tag", "xs"), "Name"),
            h("span.sm-annot-preview", { role: "columnheader" }, icon("eye", "xs"), "Preview"),
            h("span.sm-annot-status", { role: "columnheader" }, icon("check", "xs"), "Status"));
        const clear = button(local.cleared ? "Undo clear" : "Clear labels", { icon: "undo", onclick: () => {
            if (local.cleared) {
                const back = local.cleared;
                local.cleared = null;
                ctx.setParams(cell.id, { names: back }, true);
            } else {
                local.cleared = Object.assign({}, names);
                ctx.setParams(cell.id, { names: {} }, true);
                clearTimeout(local.clearTimer);
                local.clearTimer = setTimeout(() => { local.cleared = null; ctx.rerender(cell.id); }, 10000);
            }
            ctx.rerender(cell.id);
        } });
        clear.setAttribute("data-tooltip", local.cleared ? "Put the labels back" : "Empty every label (undo for 10 s)");
        // "Accept suggestions": every empty row with a real suggestion, high or likely (owner, 2026-12-06: high
        // alone left the button idle). Low, Unknown, Mixed and Artifact are never filled in bulk.
        const ACCEPTED = ["high", "likely"];
        const sure = offerOf ? groups.filter((g) => { const r = offerOf(g.id); return r && ACCEPTED.includes(r.tier) && r.name; }) : [];
        const acceptAll = sure.length ? button(ownNames ? "Accept all" : "Accept suggestions", { icon: "check", onclick: () => {
            sure.forEach((g) => { if (!String(names[g.id] || "").trim()) names[g.id] = offerOf(g.id).name; });
            // Each field takes its name as its typed value, in place: no redraw that could draw it from older settings.
            shown.forEach((g, i) => { combos[i].set(names[g.id] || ""); statusOf(rows[i][0], g); });
            paintProgress();
            paintAccept();
            countName(true);
            ctx.setParams(cell.id, { names: Object.assign({}, names) }, true);
        } }) : null;
        const paintAccept = () => {
            if (!acceptAll) return;
            const open = sure.filter((g) => !String(names[g.id] || "").trim()).length;
            acceptAll.disabled = !open;
            acceptAll.setAttribute("data-tooltip", open ? (open === 1 ? "Fills 1 empty group with its suggested name"
                : "Fills " + open + " empty groups with their suggested names") + (ownNames ? "" : "; uncertain ones (?, Unknown) stay empty")
                : "Every suggestion is in");
        };
        paintAccept();
        const more = groups.length > limit ? h("button.sm-btn-link.sm-annot-more", { type: "button",
            onclick: () => { local.showAll = true; ctx.rerender(cell.id); } }, "Show all " + groups.length + " groups") : null;
        const out = h("div.sm-annot-table" + (nameOf ? ".has-offers" : "") + (longIds ? ".has-long-ids" : ""), { role: "table", "aria-label": "Group names" }, head, rows.flat(), more,
            // With suggestions the bar ends on the "inferred" label at the right; the note takes its own line.
            h("div.sm-annot-foot" + (nameOf ? ".has-offers" : ""), null, nameOf ? N.inferred("is-foot") : null,
                h("span.sm-annot-note", null, icon("info", "xs"), "The same name on several groups joins them. Writes a new column; ",
                    h("span.sm-mono", null, source), " stays as it is.")));
        // Save names opens while the first name is typed: a click on it ends the typing.
        out.addEventListener("input", (e) => { if (e.target.value && e.target.value.trim()) waitForName(true); });
        // The table's own actions sit in the step's footer, beside Save names (owner, 2026-12-06).
        if (local.nameActs) local.nameActs.replaceChildren(...[acceptAll, clear].filter(Boolean));
        paintProgress();
        return out;
    }

    // Where one cluster is: the producing step's tissue map, the other
    // clusters in grey. Drawn once per image, restyled per cluster.
    /** The nearest ancestor that scrolls, else the page. */
    function scrollParent(node) {
        for (let el = node.parentElement; el; el = el.parentElement) {
            const y = getComputedStyle(el).overflowY;
            if ((y === "auto" || y === "scroll") && el.scrollHeight > el.clientHeight) return el;
        }
        return document.scrollingElement || document.documentElement;
    }

    function previewRow(cell, ctx, local, producer, g) {
        const host = h("div.sm-annot-preview-plot", null, h("p.sm-figure-wait", null, "Drawing the tissue…"));
        const images = ((ctx.work || {}).images || []).map(String);
        // The notebook's one current image, and its picker (scimapImagePick.js).
        const Pick = window.ScimapImagePick;
        const current = Pick ? Pick.get() : null;
        const image = current && images.includes(current) ? current : images[0];
        const pick = Pick ? Pick.control({ choices: images }) : null;
        if (Pick && !local.previewWatch) {
            local.previewWatch = Pick.watch(() => { if (local.preview) ctx.rerender(cell.id); });
        }
        const row = h("div.sm-annot-previewrow", null,
            h("div.sm-annot-preview-head", null, pick, h("strong", null, "Cluster " + g.id),
                h("span.sm-muted", null, image && !pick ? "in " + (Pick ? Pick.display(image) : image) : "")),
            host);
        ctx.drawView(producer.id, "tissue", image ? { image } : {}).then((entry) => {
            host.textContent = "";
            if (entry && !entry.error && entry.scatter && window.ScimapEmbed) {
                // The tissue map is drawn by the page (scimapEmbed.js): the group in its colour, the rest faint.
                window.ScimapEmbed.mount(host, "annot:" + producer.id + ":" + (image || "") + ":" + g.id, {
                    notebookId: ctx.nb.id, cell: producer.id, theme: "light", scatter: entry.scatter, readOnly: true,
                    focus: String(g.id) });
                return;
            }
            if (!entry || entry.error || !entry.figure) { host.append(h("p.sm-figure-error", null, (entry && entry.error) || "No tissue map")); return; }
            const fig = { ...entry, figure: { data: entry.figure.data, layout: { ...entry.figure.layout, showlegend: false, height: 300 } } };
            return window.ScimapFigures.mount(host, fig, "annot:" + producer.id + ":" + (image || "") + ":" + g.id).then((div) => {
                const traces = (div.data || []).map((t, i) => [i, String(t.name)]);
                const colors = traces.map(([i, name]) => (name === String(g.id) ? undefined : "#d3d9e2"));
                const idx = traces.filter((_, k) => colors[k]).map(([i]) => i);
                if (idx.length && window.Plotly) window.Plotly.restyle(div, { "marker.color": idx.map(() => "#d3d9e2"), "marker.opacity": idx.map(() => 0.55) }, idx);
            });
        }).catch((err) => { host.textContent = err.message; });
        return row;
    }

    // -- results ---------------------------------------------------------------

    // The headline and the unit line are the server's (headlines.py, A7):
    // effect first, p only as a gate, the unit in words. The page prints them.
    /** The words under a result's plots, in three tiers (owner, 2026-12-05:
     *  plot first, then the text, with a hierarchy): the headline and the
     *  unit; what needs checking before going on (warnings, labels a neighbor
     *  decided); then, folded, the result's own suggestions, checks and the
     *  hypothesis line. */
    function headline(cell, body, ctx) {
        const parts = [];
        const top = parts;
        const alerts = [];
        const offers = [];
        const more = [];
        if (body.headline) {
            top.push(h("p.sm-headline-main", null, h("strong", null, body.headline.strong), body.headline.rest || ""));
        }
        const scope = cell.scope_note && shownResult(cell) ? cell.scope_note : null;
        if ((body.unit && body.unit.text) || scope) {
            // QA-R5-12, BEGINNER-03: the cells it puts back are said with the unit, one click from the filtered data.
            // ROIs and Subset sort cells, they measure nothing: no unit to state.
            // A tested step says how: the test, the samples and the p in one sentence of the server's (howtested.py),
            // which holds what the unit line says.
            const unit = (!["regions", "subset"].includes(cell.tool) && ((body.how_tested && body.how_tested.text) || (body.unit && body.unit.text))) || "";
            parts.push(h("p.sm-unit" + (body.unit && body.unit.hand ? ".is-hand" : "") + (scope ? ".has-scope" : ""), null,
                unit, scope ? h("span.sm-unit-scope", null, (unit ? " · " : "") + scopeWords(scope)) : null,
                scope ? scopeSwitch(cell, ctx, scope) : null));
        }
        // Suggested names (tl.nameClusters): one short line, labelled as an interpretation.
        if (body.names_note && body.names_note.text) {
            top.push(h("p.sm-read-line.sm-names-note", null, h("span.sm-read-pill.is-interpretation", null, "Interpretation"),
                h("span", null, body.names_note.text)));
        }
        // WP36 (BIOLOGIST-R5-02): what the labels rest on, under the headline; nothing when the report is clean.
        if ((body.check_these || []).length) alerts.push(checkThese(cell, ctx, body.check_these));
        const odd = noticed(cell, ctx);
        if (odd) alerts.push(odd);
        // The slide effect check (pp.detectBatchEffect): always on Check quality; on Clustering only when its own
        // check, on the clusters, found more than Check quality did (the server's `slide_note`).
        const slideSaid = cell.slide_note || null;
        if (body.slide_effect && (cell.tool === "quality" || (slideSaid && slideSaid.kind === "cluster"))) {
            alerts.push(slideBlock(cell, ctx, body.slide_effect, slideSaid));
        }
        // D: what a result says beside its headline (clusters that follow images).
        (body.notes || []).forEach((note) => {
            if (!note || !note.text) return;
            if (note.leave_out) {
                // WP36 (BIOLOGIST-R5-01): labels a neighbor decided, and the offer to leave those cells out.
                alerts.push(basisNote(cell, ctx, note));
                return;
            }
            if (note.offer) {
                // WP30 (BIOLOGIST-R5-06): an offer, never a default. It adds a step; the user runs it.
                offers.push(note);
                return;
            }
            // "fitted": gates SCIMAP Pro fitted by GMM that decide cell types (server: results.gmm_gate_notes).
            if (note.kind === "design" || note.kind === "follows" || note.kind === "fitted" || note.kind === "edit_pending") alerts.push(h("p.sm-result-note.is-warn", null, icon("warning", "xs"), h("span", null, note.text)));
            // "reused": a Cell types run that kept the rescaled values (gates unchanged): said, not folded.
            else if (note.kind === "reused") alerts.push(h("p.sm-result-note", null, note.text));
            else more.push(h("p.sm-result-note", null, note.text));
        });
        // Strict rules: the cells a written rule kept from a type, by why and image. A note, folded with the rest
        // (owner, 2026-12-16): it explains the counts, it is not a result of its own.
        const notMet = (body.sure && body.sure.not_met) || [];
        if (notMet.length) more.push(notMetNote(notMet));
        if (offers.length) more.unshift(offerRow(cell, ctx, offers));
        // COMPUTATIONAL-R5-08 (WP32): Neighborhood detection has the check too.
        if ((cell.tool === "cluster" || cell.tool === "neighborhoods") && ctx.stability) more.push(stabilityRow(cell, ctx));
        // C7: one interpretation line, labelled Hypothesis, and the way to the
        // step's reading help in the sidebar (scimapReading.js).
        const said = window.ScimapReading && ctx.readHelp
            ? window.ScimapReading.line(body.interpretation, () => ctx.readHelp(cell.id)) : null;
        if (said) more.push(said);
        // The guided Next is not in the result: it stands under the step,
        // outside its card (render's `smAfter`), where it is not read as part
        // of the result and a folded step still shows it (owner, 2026-12-05).
        const outlined = keepRow(cell, body, ctx);
        if (!top.length && !alerts.length && !more.length) return null;
        const local = ctx.local(cell.id);
        const fold = more.length ? h("details.sm-result-more", { open: local.moreOpen ? true : null,
            ontoggle: (e) => { local.moreOpen = e.currentTarget.open; } },
        h("summary", null, icon("chevR", "xs"), h("span", null, foldTitle(offers.length, more.length - (offers.length ? 1 : 0)))),
        h("div.sm-result-more-body", null, more)) : null;
        return h("div.sm-headline", null, top, alerts.length ? h("div.sm-result-alerts", null, alerts) : null, outlined, fold);
    }

    /** Outline regions: its outlines as ROIs. Those worth a second look (thin, at the edge) can be left out in one click. */
    function keepRow(cell, body, ctx) {
        const found = body.regions_found || [];
        if (!found.length || !ctx.keepOutlines) return null;
        const doubt = found.filter((f) => f.look);
        const row = h("div.sm-result-offers");
        const run = async (leaveOut, on) => {
            const all = row.querySelectorAll("button");
            all.forEach((b) => { b.disabled = true; });
            on.classList.add("is-busy");
            try { await ctx.keepOutlines(cell.id, leaveOut); } catch (err) { ctx.toast(err.message); }
            on.classList.remove("is-busy");
            all.forEach((b) => { b.disabled = false; });
        };
        const some = doubt.length && doubt.length < found.length;
        const shown = shownRun(cell);
        if (cell.kept_rois && shown && cell.kept_rois === shown.run_id) {
            row.append(h("p.sm-result-note", null, "Kept as ROIs. ",
                h("button.sm-btn-link", { type: "button", title: "Draws the outlines again. ROIs you changed stay as they are.",
                    onclick: (e) => run([], e.currentTarget) }, "Keep again")));
            return row;
        }
        row.append(h("div.sm-result-offer-buttons", null,
            button(some ? "Keep all " + n(found.length) + " as ROIs" : "Keep as ROIs", { class: "sm-btn-sm", icon: "outline",
                title: "Draws them in the viewer and labels their cells", onclick: (e) => run([], e.currentTarget) }),
            some ? button("Keep " + n(found.length - doubt.length) + ", leave out the " + n(doubt.length) + " to look at", { class: "sm-btn-sm",
                title: "Leaves out the thin ones and those at the tissue's edge (Look at, in the table)",
                onclick: (e) => run(doubt.map((f) => ({ image: f.image, region: f.region })), e.currentTarget) }) : null));
        return row;
    }

    /** Rules not met, as a note: one line saying what the table counts, then the table. */
    function notMetNote(notMet) {
        const total = notMet.reduce((a, r) => a + (Number(r.cells) || 0), 0);
        const types = [...new Set(notMet.map((r) => r.type))];
        const rows = notMet.map((r) => h("tr", null, h("td", null, r.type), h("td.is-muted", null, r.why),
            h("td.is-muted", null, r.image), h("td.is-num", null, n(r.cells))));
        return h("div.sm-stack", { style: { maxWidth: "640px" } },
            h("p.sm-result-note", null, n(total) + (total === 1 ? " cell" : " cells") + " matched "
                + (types.length === 1 ? types[0] : types.length + " cell types") + " but did not meet a rule you wrote,"
                + " so " + (total === 1 ? "it was" : "they were") + " not called "
                + (types.length === 1 ? "that type" : "those types") + ". By reason and image:"),
            h("table.sm-table", null, h("thead", null, h("tr", null, h("th", null, "Cell type"), h("th", null, "Why"),
                h("th", null, "Image"), h("th.is-num", null, "Cells"))), h("tbody", null, rows)));
    }

    /** The fold's title: what is in it, counted. */
    function foldTitle(offers, others) {
        const bits = [];
        if (offers) bits.push(offers === 1 ? "1 suggestion" : offers + " suggestions");
        if (others) bits.push(others === 1 ? "1 note" : others + " notes");
        return "Suggestions and notes" + (bits.length ? " · " + bits.join(", ") : "");
    }

    /** A result's offers in one row (Merge 3 and 4, Merge 12 and 25…): one
     *  button each, what it does on hover, and one line for what they share. */
    function offerRow(cell, ctx, notes) {
        const allMerge = notes.every((nt) => nt.offer.tool === "name_groups");
        return h("div.sm-result-offers", null,
            h("div.sm-result-offer-buttons", null, notes.map((nt) => button(nt.offer.label, { class: "sm-btn-sm", icon: "plus",
                title: nt.text, onclick: () => ctx.addTool(nt.offer.tool, nt.offer.params || {}, cell.id, { offer: true }) }))),
            h("p.sm-result-note", null, allMerge
                ? "Each adds a Name groups step that gives the pair one name, in a new column; these clusters are kept."
                : notes.length === 1 ? notes[0].text : "Each adds a step; nothing here is changed."));
    }

    /** A Computed tag: a number the run counted, not a reading of it. */
    function computedPill() {
        return h("span.sm-read-pill.is-observed", null, "Computed");
    }

    /** The slide effect check (pp.detectBatchEffect, server: results.slide_record, slide.notes): the verdict
     *  (computed), one short reason, the offer or the note the recommendation asks for, and the images and
     *  markers involved, folded. On Clustering, the suggested names that split by image (an interpretation). */
    function slideBlock(cell, ctx, se, said) {
        const head = (said && said.headline) || se.headline || {};
        const verdict = se.verdict || "not assessed";
        const tone = verdict === "strong" || verdict === "some" ? ".is-warn" : "";
        const line = h("p.sm-slide-line", null, computedPill(),
            h("span", null, h("strong", null, head.strong || "Slide effect: " + verdict), head.rest || ""));
        const why = se.why ? h("p.sm-slide-why", null, se.why) : null;
        const splits = (se.splits || []).slice(0, 3);
        const names = splits.length ? h("p.sm-slide-names", null, h("span.sm-read-pill.is-interpretation", null, "Interpretation"),
            h("span", null, splits.map((s) => s.name + " (" + Object.keys(s.clusters).join(", ") + ")").join("; ") +
                (splits.length === 1 ? " splits" : " split") + " by image.")) : null;
        return h("div.sm-slide" + tone, { "data-slide": verdict }, line, why, names,
            slideAdvice(cell, ctx, said), slideFold(se));
    }

    /** The offer (Run batch correction before clustering) or the note the recommendation asks for. */
    function slideAdvice(cell, ctx, said) {
        if (!said) return null;
        if (said.offer) {
            return h("div.sm-slide-act", null, slideButton(ctx, said.offer, false),
                h("span.sm-slide-act-text", null, said.offer.text));
        }
        const note = said.note;
        if (!note || !note.text) return null;
        const line = h("p.sm-slide-note" + (note.tone === "warn" ? ".is-warn" : ""), null,
            note.tone === "warn" ? icon("warning", "xs") : icon("info", "xs"), h("span", null, note.text));
        // A correction the recommendation advises against: offered, quietly, never as the default.
        return note.anyway ? [line, h("div.sm-slide-act", null, slideButton(ctx, note.anyway, true))] : line;
    }

    /** Insert the Batch correction step: before the Clustering step it names, else after Check quality. A step
     *  added, nothing run (a result's own offer, so a guided analysis lets it through). */
    function slideButton(ctx, offer, quiet) {
        const go = button(offer.label, { class: "sm-btn-sm", kind: quiet ? "quiet" : null, icon: quiet ? null : "plus", onclick: async () => {
            go.disabled = true;
            const nb = ctx.notebook ? ctx.notebook() : ctx.nb;
            const cells = (nb && nb.cells) || [];
            let after = offer.after || null;
            if (offer.before) {
                const at = cells.findIndex((c) => c.id === offer.before);
                if (at > 0) after = cells[at - 1].id;
            }
            try {
                const id = await ctx.addTool(offer.tool, offer.params || {}, after, { offer: true });
                if (!id) go.disabled = false;
            } catch (e) {
                go.disabled = false;
                if (ctx.toast) ctx.toast((e && e.message) || "Batch correction could not be added.");
            }
        } });
        return go;
    }

    /** The images and markers involved, folded: per image its shift, which way, the markers driving it and its
     *  mixing; the shifted markers; SCIMAP Pro's own reasons. The image is the unit. */
    function slideFold(se) {
        const images = (se.images || []).filter((r) => r.judged);
        if (!images.length && !(se.reasons || []).length) return null;
        const flagged = new Set(se.flagged || []);
        const rows = images.slice().sort((a, b) => (flagged.has(b.image) - flagged.has(a.image)) || ((b.shift || 0) - (a.shift || 0)));
        const way = (r) => (!flagged.has(r.image) ? "—" : (r.direction || 0) > 0 ? "Brighter" : "Dimmer");
        const fix = (v) => (v === null || v === undefined ? "—" : Number(v).toFixed(2));
        const table = rows.length ? h("table.sm-table.sm-slide-table", null,
            h("thead", null, h("tr", null, h("th", null, "Image"), h("th.is-num", null, "Shift"), h("th", null, "Background"),
                h("th", null, "Markers"), h("th.is-num", null, "Mixing"))),
            h("tbody", null, rows.map((r) => h("tr" + (flagged.has(r.image) ? ".is-flagged" : ""), null,
                h("td", null, r.image), h("td.is-num", null, fix(r.shift)), h("td.is-muted", null, way(r)),
                h("td.is-muted", null, flagged.has(r.image) ? (r.markers || "—") : "—"), h("td.is-num", null, fix(r.mixing)))))) : null;
        // The server's order: what drives the flagged images first (results.slide_record).
        const judgedMarkers = (se.marker_rows || []).filter((m) => m.judged).length;
        const markers = (se.markers || []).length ? h("p.sm-slide-markers", null, h("span.sm-slide-k", null, "Shifted markers"),
            se.markers.join(", ") + (judgedMarkers ? " · " + se.markers.length + " of " + judgedMarkers : "")) : null;
        const reasons = (se.reasons || []).length ? h("ul.sm-slide-reasons", null, se.reasons.map((r) => h("li", null, r))) : null;
        const count = se.n_judged ? " · " + se.n_judged + " images" : "";
        return h("details.sm-slide-more", null, h("summary", null, icon("chevR", "xs"), h("span", null, "Images and markers" + count)),
            h("div.sm-slide-more-body", null, table, markers, reasons,
                h("p.sm-slide-unit", null, "Each image against the others. Shift: share of a marker's dynamic range. Mixing: 1 is fully mixed.")));
    }

    /** Before a Clustering step runs: Check quality's verdict and the offer to correct first. */
    function slideBefore(cell, ctx) {
        const said = cell.slide_note;
        if (!said || said.kind !== "before" || !said.offer || shownResult(cell)) return null;
        return h("div.sm-scope-note.sm-slide-before", { role: "note" }, h("span.sm-dot"),
            h("span.sm-banner-text", null, said.text || "Check quality found a slide effect."),
            slideButton(ctx, said.offer, false));
    }

    /** WP36 (BIOLOGIST-R5-02, D16): Cell types from gates' "Check these" list, each line counted by SCIMAP Pro;
     *  a marker read as unmeasured links to its gate. */
    /** What does not fit in the gates and cell types a result rests on (server: secondlook.py): in full where they were
     *  made, one line a click opens under every step that uses them. */
    function noticed(cell, ctx) {
        const all = ctx.noticed ? ctx.noticed(cell.id) : [];
        if (!all.length) return null;
        const local = ctx.local(cell.id);
        const here = ["gate", "celltypes", "name_groups", "prepare"].includes(cell.tool);
        if (!here && !local.oddOpen) {
            return h("div.sm-check-these", null, h("button.sm-btn-link.sm-check-more", { type: "button", "aria-expanded": "false",
                onclick: () => { local.oddOpen = true; ctx.rerender(cell.id, true); } },
            "Rests on " + all.length + (all.length === 1 ? " thing" : " things") + " worth a look"));
        }
        const fine = (d) => ctx.op({ op: "settle_doubt", id: d.id, seen: d.seen, text: "Looked at, and it is right." });
        return h("div.sm-check-these", null, h("span.sm-check-title", null, "Worth a look"),
            h("ul", null, all.map((d) => h("li", null, h("span", { "data-tooltip": d.seen }, d.short || d.seen), " ",
                d.marker ? h("button.sm-btn-link.sm-check-gate", { type: "button", onclick: () => openGate(cell, ctx, d.marker) },
                    "Open the " + d.marker + " gate") : null, " ",
                h("button.sm-btn-link.sm-check-gate", { type: "button", "data-tooltip": "Not said again, here or by BioCognia Intelligence",
                    onclick: () => fine(d) }, "Looks right")))),
            here ? null : h("button.sm-btn-link.sm-check-more", { type: "button", "aria-expanded": "true",
                onclick: () => { local.oddOpen = false; ctx.rerender(cell.id, true); } }, "Show less"));
    }

    function checkThese(cell, ctx, lines) {
        // The first few, the rest a click away: a wall of twelve sentences was read by nobody.
        const local = ctx.local(cell.id);
        const all = lines;
        const fold = all.length > CHECKS_SHOWN + 1 && !local.checksOpen;
        if (fold) lines = all.slice(0, CHECKS_SHOWN);
        const more = all.length > CHECKS_SHOWN + 1 ? h("button.sm-btn-link.sm-check-more", { type: "button", "aria-expanded": String(!fold),
            onclick: () => { local.checksOpen = fold; ctx.rerender(cell.id, true); } },
        fold ? all.length - CHECKS_SHOWN + " more" : "Show fewer") : null;
        return h("div.sm-check-these", null, h("span.sm-check-title", null, "Check these"),
            h("ul", null, lines.map((line) => h("li", null,
                h("span", { "data-tooltip": line.detail || null }, line.text), " ",
                line.marker ? h("button.sm-btn-link.sm-check-gate", { type: "button",
                    onclick: () => openGate(cell, ctx, line.marker) }, "Open the " + line.marker + " gate") : null,
                line.marker && line.combine ? " " : null,
                // "(likely)" calls counted as their type: the builder's Merge likely calls, then run again
                line.combine && (cell.params || {}).likely !== "" ? h("button.sm-btn-link.sm-check-gate", { type: "button",
                    "data-tooltip": "Run again with each likely call counted as its type (no \"(likely)\" label)",
                    onclick: () => { ctx.setParams(cell.id, { likely: "" }, true); ctx.run(cell.id); } },
                    "Combine with their types") : null))), more);
    }
    /** How many lines Check these opens with. */
    const CHECKS_SHOWN = 3;

    /** The notebook's gate step on `marker`; with none yet, a gate step is added on it, on this step's data. */
    /** The Gate on the data step at `marker` (and `o.image`, the one its two-marker plot shows). `o.back`: the Cell types
     *  step it was opened from -- its Apply then sends the gates, folds the Gate step and recomputes that step
     *  (scimapGate.js). A new Gate step goes before that step, else after `cell`. */
    async function openGate(cell, ctx, marker, o) {
        const opts = o || {};
        const nb = ctx.notebook ? ctx.notebook() : ctx.nb;
        const cells = (nb && nb.cells) || [];
        const gate = cells.find((c) => c.tool === "gate");
        const params = Object.assign(marker ? { marker } : {}, opts.image ? { focus: opts.image } : {});
        if (!gate) {
            const at = cells.findIndex((c) => c.id === cell.id);
            const after = opts.back ? (at > 0 ? cells[at - 1].id : null) : cell.id;
            const answer = await ctx.op({ op: "add_cell", tool: "gate", params, after, data_id: cell.data_id || "main" });
            const id = answer && answer.created && answer.created[0];
            if (id) {
                if (opts.back) ctx.local(id).back = opts.back;
                ctx.goStep(id);
            }
            return;
        }
        const local = ctx.local(gate.id);
        if (opts.back) local.back = opts.back;
        if (local.gate) {
            if (marker) local.gate.p.marker = marker;
            if (opts.image) Object.assign(local.gate.p, { focus: opts.image, shown: null });
            local.gate.p.quadrant = null;
        }
        ctx.setParams(gate.id, Object.assign({ quadrant: null }, params), true);
        if (gate.collapsed) await ctx.op({ op: "set_collapsed", id: gate.id, collapsed: false });
        ctx.goStep(gate.id);
        if (ctx.rerender) ctx.rerender(gate.id);
    }

    // -- Edit gates, from Cell types ---------------------------------------------------------------------

    /** What the step's map shows now (scimapEmbed.js `looking`): the image, its viewer project, and the first
     *  marker overlaid that is not a stain (the server's list, `stainsOf`). Nothing when no map of this step is on
     *  the page. */
    async function lookingAt(cell, ctx) {
        const embed = window.ScimapEmbed && window.ScimapEmbed.find ? window.ScimapEmbed.find(cell.id + ":") : null;
        if (!embed || !embed.looking) return {};
        let at = {};
        try { at = await embed.looking(); } catch (err) { at = {}; }
        const stains = stainsOf(ctx);
        const marker = (at.channels || []).find((c) => c !== at.nuclear && !stains.has(c)) || null;
        return Object.assign({}, at, { marker });
    }

    /** Cell types' Edit gates, on the map's bar beside Tissue map | Image overlay (scimapViews.js `beside`):
     *  change a gate in the viewer or on the data, on the image the map shows and the first marker overlaid there;
     *  applying comes back and recomputes this step as a new version. */
    function editGatesButton(cell, ctx) {
        const open = async (e) => {
            const anchor = e.currentTarget;
            const at = await lookingAt(cell, ctx);
            const where = [at.image ? "on " + at.image : "", at.marker ? at.marker + " first" : ""].filter(Boolean).join(", ");
            const viewable = canView(cell, ctx);
            const items = [{ label: "Gate in the viewer", icon: "image", hint: where || "On the tissue",
                disabled: !viewable.ok, title: viewable.ok ? null : viewable.why,
                onSelect: () => gateInViewer(cell, ctx, at) },
            { label: "Gate on the data", icon: "sliders", hint: where || "On each marker's histogram",
                onSelect: () => openGate(cell, ctx, at.marker, { image: at.image, back: cell.id }) }];
            ctx.menu(anchor, items);
        };
        return h("button.sm-emb-btn.sm-emb-gates", { type: "button", "aria-haspopup": "menu",
            "data-tip": "Change a gate, then recompute these cell types as a new version", onclick: open },
        icon("sliders", "xs"), h("span", null, "Edit gates"));
    }

    async function gateInViewer(cell, ctx, at) {
        const ws = ctx.ws;
        if (!ws || !ws.openViewer) return;
        if (ws.flush) await ws.flush();
        const tool = ctx.tools[cell.tool] || {};
        ws.openViewer({ tool: "gating", project: at.project || null, marker: at.marker || null, cell: cell.id,
            cellName: tool.name || "Cell types", note: at.note || null });
    }

    /** Back from editing gates (the viewer's Done, the Gate step's Done): this step opened and, when the gates
     *  changed, run again as its next version, its progress saying so. */
    async function recompute(cellId, ctx) {
        const nb = ctx.notebook ? ctx.notebook() : ctx.nb;
        const cell = ((nb && nb.cells) || []).find((c) => c.id === cellId);
        if (!cell) return;
        if (cell.collapsed) await ctx.op({ op: "set_collapsed", id: cell.id, collapsed: false });
        ctx.goStep(cell.id);
        if (cell.state === "running" || cell.state === "queued") return;
        const now = cell.version || cell.versions || 1;
        if (cell.state !== "outdated") {
            ctx.toast("No gate changed: the cell types stay as v" + now + ".");
            return;
        }
        regating(ctx, cell.id, { version: (cell.versions || 0) + 1, from: (shownRun(cell) || {}).run_id || null, at: Date.now() });
        ctx.run(cell.id);
    }

    /** The recompute notes of this notebook's steps, kept for the tab (a reload mid-run keeps the words). */
    function regating(ctx, cellId, note) {
        const key = "plexora:scimap-regating:" + ((ctx.nb && ctx.nb.id) || "");
        let all = {};
        try { all = JSON.parse(window.sessionStorage.getItem(key) || "{}") || {}; } catch (err) { all = {}; }
        if (note === undefined) return all[cellId] || null;
        if (note === null) delete all[cellId];
        else all[cellId] = note;
        try { window.sessionStorage.setItem(key, JSON.stringify(all)); } catch (err) { /* the run goes on */ }
        return note;
    }

    /** Over a running recompute: what it is doing and as which version. Once it is over, the note goes. */
    function regateLine(cell, ctx) {
        const note = regating(ctx, cell.id);
        if (!note) return null;
        const busy = cell.state === "running" || cell.state === "queued";
        if (!busy) {
            // Before the server says it runs, a moment; after, the run is over.
            if (Date.now() - (note.at || 0) > 15000 || (shownRun(cell) || {}).run_id !== note.from) regating(ctx, cell.id, null);
            return null;
        }
        return h("p.sm-regate-line", { role: "status" },
            h("span", null, h("strong", null, "Applying your gates and recomputing the cell types as v" + note.version + "."),
                " On large images this can take a while."));
    }

    /** WP36 (BIOLOGIST-R5-01): the share of a spatial step's labels a neighbor decided, and "Leave
     *  neighbor-decided cells out": a Subset before the step (tl.subset, nothing relabelled) that the step moves
     *  onto and runs on. A subset made so already is reused. */
    function basisNote(cell, ctx, note) {
        const offer = note.leave_out;
        const column = Object.keys(offer.params.where || {})[0];
        const go = button(offer.label, { class: "sm-btn-sm", onclick: async () => {
            go.disabled = true;
            try {
                const made = ((ctx.view && ctx.view.data) || []).find((d) => d.source === offer.data_id && !d.missing
                    && d.where && d.where[column] && JSON.stringify(d.where[column]) === JSON.stringify(offer.params.where[column]));
                if (made) {
                    await ctx.op({ op: "set_data", id: cell.id, data_id: made.id });
                    ctx.run(cell.id);
                    return;
                }
                const nb = ctx.notebook ? ctx.notebook() : ctx.nb;
                const cells = (nb && nb.cells) || [];
                const at = cells.findIndex((c) => c.id === cell.id);
                const answer = await ctx.op({ op: "add_cell", tool: offer.tool, params: offer.params,
                    after: at > 0 ? cells[at - 1].id : null, data_id: offer.data_id, switch: [cell.id], offer: true });
                const id = answer && answer.created && answer.created[0];
                if (!id) return;
                await ctx.run(id);
                ctx.run(cell.id);
            } catch (e) {
                go.disabled = false;
                ctx.toast((e && e.message) || "The cells could not be left out.");
            }
        } });
        return h("p.sm-result-note.is-warn.sm-basis-note", null, computedPill(), h("span", null, note.text), go);
    }

    /** A clustering's stability check, on demand (QA-DATA-01): reseeds and
     *  shuffled markers on a sample, nothing written. The line once it ran. */
    function stabilityRow(cell, ctx) {
        const row = h("p.sm-stability");
        const show = (found) => {
            row.innerHTML = "";
            if (found && found.text) {
                row.classList.toggle("is-warn", found.verdict === "continuum" || found.verdict === "unstable");
                row.append(h("span", null, found.text));
                return;
            }
            const go = button("Check stability", { class: "sm-btn-sm", icon: "shield", onclick: () => {
                go.disabled = true;
                go.textContent = "Checking…";
                ctx.stability(cell.id, true).then((found) => {
                    show(found);
                    // The neighborhoods table and the Suggested names table's Stable column take each one's call
                    // from the check: draw them again.
                    if ((cell.tool === "neighborhoods" || cell.tool === "cluster") && ctx.refreshResult) ctx.refreshResult(cell.id);
                }).catch((e) => {
                    go.disabled = false;
                    go.textContent = "Check stability";
                    row.append(h("span.sm-stability-err", null, " " + ((e && e.message) || "The check failed.")));
                });
            } });
            row.append(go, h("span.sm-stability-hint", null, cell.tool === "neighborhoods"
                ? "Regroups with other seeds and shuffled mixes, on a sample. Nothing is written."
                : "Reclusters with other seeds and shuffled markers, on a sample. About a minute; nothing is written."));
        };
        ctx.stability(cell.id, false).then(show).catch(() => show(null));
        return row;
    }

    // -- results: the views of the step's result -------------------------------

    // Every plot is one of SCIMAP Pro's, drawn from what the run stored; the
    // bar on each switches and narrows it without running the step again
    // (scimapViews.js). A composition's table and a UMAP's embedding are views
    // the page draws itself, so they come in as hooks.
    function resultBody(cell, ctx, body, figs, run) {
        const tool = cell.tool;
        if (tool === "umap") return umapResult(cell, ctx, body, figs, run);
        const hooks = {};
        if (tool === "markers" && body.table) {
            // Top markers, drawn by the page (scimapMarkers.js); the swatches in the plots' colours (`body.colors`,
            // from the data the step ran on) and each group's suggested name.
            const column = body.column;
            const lookup = ctx.colorOf(column);
            const stored = body.colors || {};
            const colorOf = (g, i) => stored[String(g)] || lookup(g, i);
            const nameOf = ctx.nameOf(column, cell.data_id || "main");
            hooks.markers = (opts, key, onMarker) => window.ScimapMarkers.render({ body, opts, key, colorOf, nameOf, onMarker });
            hooks.markersCsv = (opts) => window.ScimapMarkers.csv(body, opts);
        }
        if (tool === "cluster" && window.ScimapRelated) {
            // Related clusters (scimapRelated.js): the tree, the groups a cut proposes and the merges, in the plot's
            // colours, with the suggested names and each cluster's stability call the names table shows.
            const column = body.column || body.label;
            const lookup = ctx.colorOf(column);
            const stored = body.colors || {};
            const cats = (body.groups || []).map((g) => String(g.id));
            const colorOf = (id, i) => stored[String(id)] || lookup(id, cats.includes(String(id)) ? cats.indexOf(String(id)) : i);
            const nameOf = ctx.nameOf(column, cell.data_id || "main");
            const stable = body.stable_checked
                ? Object.fromEntries((body.names || []).map((r) => [String(r.cluster), r.stable || null])) : null;
            hooks.related = (args) => window.ScimapRelated.render(Object.assign({ cell, ctx, colorOf, nameOf, stable }, args));
        }
        if (tool === "celltypes" && window.ScimapRelated) {
            // Related cell types (owner, 2027-01-02): the types as called, in the plots' colours; a type is its own name.
            hooks.related = (args) => {
                const lookup = ctx.colorOf(args.payload.column), stored = args.payload.colors || {};
                const at = (args.payload.clusters || []).map(String);
                return window.ScimapRelated.render(Object.assign({ cell, ctx, nameOf: null, stable: null,
                    colorOf: (id, i) => stored[String(id)] || lookup(id, at.includes(String(id)) ? at.indexOf(String(id)) : i) }, args));
            };
        }
        if (tool === "neighborhoods" && window.ScimapRelated) {
            // Related neighborhoods (owner, 2026-12-16): the same tree and merge-by-naming, in the plot's colours,
            // each neighborhood's suggested name (its defining cell types) and its stability call once checked.
            const column = body.column || body.label;
            const lookup = ctx.colorOf(column);
            const stored = body.colors || {};
            const cats = (body.groups || []).map((g) => String(g.id));
            const colorOf = (id, i) => stored[String(id)] || lookup(id, cats.includes(String(id)) ? cats.indexOf(String(id)) : i);
            const typed = ctx.nameOf(column, cell.data_id || "main");
            const rows = (body.niches && body.niches.rows) || [];
            const suggested = new Map(rows.map((r) => [String(r.id), r.name]));
            const nameOf = (id) => {
                const rec = typed(id);
                if (rec && rec.name) return rec;
                const name = suggested.get(String(id));
                return name ? { name } : null;
            };
            const stable = body.niches && body.niches.checked
                ? Object.fromEntries(rows.map((r) => [String(r.id), r.stability ? { call: r.stability } : null])) : null;
            hooks.related = (args) => window.ScimapRelated.render(Object.assign({ cell, ctx, colorOf, nameOf, stable }, args));
        }
        // What a script printed is its result where it left no table, and stands under the table where it left one.
        const printed = typeof body.printed === "string" && body.printed.trim()
            ? () => h("pre.sm-details.sm-printed", { "aria-label": "Printed by the script", tabindex: "0" }, body.printed) : null;
        if (tool === "composition") hooks.table = () => compositionTable(cell, ctx, body);
        else if (body.table) hooks.table = () => plainTable(cell, ctx, body.table);
        else if (printed) hooks.table = printed;
        const out = [window.ScimapViews.grid(cell, ctx, run, figs, hooks)];
        if (printed && body.table) out.push(printed());
        if (tool === "neighborhoods" && body.niches && (body.niches.rows || []).length) out.push(nicheTable(cell, ctx, body.niches));
        if (tool === "cluster" && (body.names || []).length) out.push(namesTable(cell, ctx, body));
        if (body.mapping && body.groups) out.push(mappingTable(cell, ctx, body));
        setCsv(cell, ctx, body);
        return h("div.sm-result-body", null, out);
    }

    // Neighborhood detection, each neighborhood across images (server: results._niches / niche_calls). The
    // image is the unit: per-image ratios, "k of n images", a p only from six images. No composite score:
    // stability, presence and the defining types sit side by side; a verdict word only where they agree.
    const NICHE_STABLE = {
        held: ["Holds together", "A reseeded run keeps most of its cells together, and they are not closer to another neighborhood."],
        loose: ["Not re-found", "A reseeded run does not keep its cells together: it may come from the grouping rather than the tissue."],
        between: ["Sits between", "Many of its cells are closer to another neighborhood than to their own."],
        partly: ["Partly", "A reseeded run keeps some of its cells together: neither clearly re-found nor lost."],
    };

    /** A Stable word and its tooltip for a cluster or a neighborhood (`noun`), from one table of words. */
    function stableWords(call, noun) {
        const st = call && NICHE_STABLE[call];
        if (!st) return null;
        return [st[0], noun === "neighborhood" ? st[1] : st[1].replace(/neighborhood/g, noun)];
    }

    /** Clustering's Stable cell: the word, its meaning and the numbers behind it on hover; a dash for a cluster the
     *  check's sample did not reach. */
    function clusterStable(stable) {
        const w = stableWords(stable && stable.call, "cluster");
        if (!w) return h("td.is-muted", { "data-tooltip": "Too few of its cells in the check's sample to say." }, "–");
        const pctOf = (v) => (v === null || v === undefined ? null : Math.round(Number(v) * 100) + "%");
        const kept = pctOf(stable.stability);
        const near = pctOf(stable.between);
        const numbers = [kept ? kept + " of its sampled cells stay together when reseeded" : null,
            near ? near + " are closer to another cluster" : null].filter(Boolean).join("; ");
        return h("td.sm-stable-cell" + (stable.call === "loose" || stable.call === "between" ? ".is-warn" : ""),
            { "data-tooltip": w[1] + (numbers ? " " + numbers + "." : "") }, w[0]);
    }

    function foldText(x) {
        if (x == null) return "";
        return (x >= 10 ? x.toFixed(0) : x.toFixed(1)) + "×";
    }

    function nicheType(t, niches) {
        const unit = niches.word || "image", units = niches.words || unit + "s";
        const tip = [t.kind + ": " + foldText(t.fold) + " its share of the " + unit
            + (t.pooled ? " (all cells pooled: no " + unit + " has enough of this neighborhood)" : " (median over " + t.n + " " + units + "; log2 ratio " + (t.log2 != null ? t.log2.toFixed(2) : "–") + ")")
            + (t.share != null ? "; " + pct(t.share * 100) + " of the neighborhood" : "") + "."];
        if (!t.pooled) tip.push("More " + t.kind + " than in the " + unit + " as a whole in " + t.k + " of " + t.n + " " + units + ".");
        return h("span.sm-niche-type", { "data-tooltip": tip.join(" ") },
            h("strong", null, t.kind), " " + foldText(t.fold),
            t.pooled ? null : h("span.sm-niche-k", null, " · " + t.k + "/" + t.n));
    }

    /** The neighborhoods one holds nearly the same mix as, short: "domain_1" -> "1", more than two as a count. */
    function nearWords(ids) {
        if (ids.length > 2) return ids.length + " others";
        const cut = (id) => String(id).replace(/^.*_(?=[^_]+$)/, "");
        return ids.map(cut).join(" and ");
    }

    function nicheTable(cell, ctx, niches) {
        const unit = niches.word || "image";
        const units = niches.words || unit + "s";
        const tops = niches.rows.some((r) => r.top && r.top.share != null) && niches.rows[0].n_images > 1;
        const rows = niches.rows.map((r) => {
            const st = stableWords(r.stability, "neighborhood");
            const verdict = r.verdict ? h("span.sm-niche-verdict" + (r.verdict === "Holds up" ? ".is-ok" : ".is-warn"), {
                "data-tooltip": r.verdict === "Holds up"
                    ? "Stable when regrouped, present in most " + units + (niches.testable ? ", and its top cell type comes back " + unit + " after " + unit + "." : ".")
                    : (r.mostly_one ? pct(r.top.share * 100) + " of its cells come from " + r.top.name + "."
                        : r.few_images ? "Present in only " + r.present + " of " + r.n_images + " " + units
                        + (r.stability === "held" ? ", although it holds together when regrouped." : ".")
                        : "Not stable when regrouped.") + " Check it on the tissue before naming it.",
            }, r.verdict) : null;
            return h("tr", null,
                h("td", null, r.id),
                h("td", null, r.name, (r.near || []).length ? h("span.sm-niche-near", {
                    "data-tooltip": "Nearly the same mix as " + r.near.join(", ") + ": likely one compartment." }, " ≈ " + nearWords(r.near)) : null),
                h("td.is-num", null, n(r.cells)),
                h("td", null, h("div.sm-niche-types", null, (r.types || []).map((t) => nicheType(t, niches)))),
                h("td.is-num" + (r.few_images ? ".sm-niche-few" : ""), {
                    "data-tooltip": "Present (at least " + Math.round((niches.presence || 0.01) * 100) + "% of the " + unit + "'s cells) in "
                        + r.present + " of " + r.n_images + " " + units + "; at least " + niches.min_cells + " of its cells in " + r.counted + "." },
                    r.present + " of " + r.n_images),
                tops ? h("td" + (r.mostly_one ? ".sm-niche-few" : ""), {
                    "data-tooltip": "The " + unit + " that holds the most of this neighborhood's cells, and how much of them." },
                    r.top && r.top.share != null ? [h("span.sm-niche-top", null, r.top.name), " " + Math.round(r.top.share * 100) + "%"] : "–") : null,
                // Before Check stability runs the column says nothing ("Not checked" on every row): it is left out.
                niches.ran ? h("td.sm-niche-stable" + (st ? "" : ".is-muted"), st ? { "data-tooltip": st[1] } : null, st ? st[0] : "–") : null,
                h("td", null, verdict));
        });
        const table = h("table.sm-table.sm-niche-table", null,
            h("thead", null, h("tr", null, h("th", null, "Neighborhood"), h("th", null, "Suggested name"), h("th.is-num", null, "Cells"),
                h("th", { "data-tooltip": "The cell types that set it apart: each one's share in the neighborhood over its share of the " + unit + ", and in how many " + units + " it is higher." }, "Defined by"),
                h("th.is-num", null, "In " + units), tops ? h("th", null, "Most from") : null, niches.ran ? h("th", null, "Stable") : null,
                // The pill is the two signals together, not a second stability call (owner 2026-12-16): say so.
                h("th", { "data-tooltip": "Stable, In " + units + " and Most from read together. Holds up: stable when regrouped and present in most "
                    + units + ". Doubtful: not stable, present in few " + units + ", or half of it from one. Blank: neither." }, "Overall"))),
            h("tbody", null, rows));
        const actions = [];
        if (niches.name_offer) {
            const offer = niches.name_offer;
            actions.push(button(offer.label, { class: "sm-btn-sm", icon: "pen", title: offer.text,
                onclick: () => ctx.addTool(offer.tool, offer.params || {}, cell.id, { offer: true }) }));
        }
        const compare = niches.compare || {};
        if ((compare.offers || []).length) {
            actions.push(button("Compare by…", { class: "sm-btn-sm", icon: "compare", title: compare.text,
                onclick: (e) => ctx.menu(e.currentTarget, compare.offers.map((o) => ({ label: o.label, icon: "compare",
                    title: compare.text, onSelect: () => ctx.addTool(o.tool, o.params || {}, cell.id, { offer: true }) }))) }));
        } else if (compare.reason) {
            actions.push(h("span.sm-muted", null, compare.reason));
        }
        if (!niches.ran && ctx.stability) {
            const go = button("Check stability", { class: "sm-btn-sm", icon: "shield", onclick: () => {
                go.disabled = true;
                go.textContent = "Checking…";
                ctx.stability(cell.id, true).then(() => { if (ctx.refreshResult) ctx.refreshResult(cell.id); }).catch((e) => {
                    go.disabled = false;
                    go.textContent = "Check stability";
                    ctx.toast((e && e.message) || "The check failed.");
                });
            } });
            actions.push(go);
        }
        return h("div.sm-stack.sm-niches", null,
            h("span.sm-section-label", null, "Each neighborhood across " + units),
            table,
            niches.no_test ? h("p.sm-niche-note", null, niches.no_test) : null,
            h("p.sm-niche-note", null, "Each " + unit + " counts once. A cell type in a neighborhood is not tested cell by cell: "
                + "the neighborhoods were built from these mixes."),
            actions.length ? h("div.sm-niche-actions", null, actions) : null);
    }

    // Every cell of the embedding, drawn on the GPU, with a lasso that tests
    // every cell (scimapEmbed.js). The selection is the app's, keyed by
    // project and mask label, so the viewer shows the same cells. Its Annotate
    // panel is in the plot sidebar; the step's view switch sits in its bar.
    function umapResult(cell, ctx, body, figs, run) {
        const local = ctx.local(cell.id);
        local.csv = null;
        const color = (cell.params && cell.params.color) || ((run.effective || {}).display || {}).color || body.color || "";
        const embeds = new Map();
        const hooks = {
            instance: (panel) => embeds.get(panel) || embeds.values().next().value || null,
            embedding: (host, extras) => {
                const own = extras.color;
                const embed = window.ScimapEmbed.mount(host, cell.id + ":" + run.run_id + (own ? ":" + extras.panel : ""), {
                    notebookId: ctx.nb.id, cell: cell.id, theme: "light", key: (run.effective || {}).label || "X_umap", color: own || color,
                    leading: extras.leading, trailing: extras.trailing, cmap: extras.cmap, onCmap: extras.onCmap,
                    onAnnotate: () => {
                        ctx.inspect(cell.id, extras.panel || window.ScimapViews.firstPanel(cell.id), "annotate");
                    },
                    onColor: (column) => (own ? extras.onColor(column) : ctx.setColor(cell.id, column)),
                    onViewInTissue: () => {
                        if (window.PlexoraCellSelection) window.PlexoraCellSelection.setMode("only");
                        ctx.viewInViewer(cell.id, {});
                    },
                    onOpenInViewer: (handoff) => ctx.openEmbedding(cell.id, handoff),
                    onLabeled: () => ctx.refreshView(),
                    // The download draws the color and the colour map the plot shows.
                    download: (anchor) => window.ScimapViews.download(anchor, window.ScimapViews.step(cell.id),
                        { id: extras.panel || window.ScimapViews.firstPanel(cell.id), view: "embedding",
                          opts: { cmap: embed.cmapName(), color: embed.state.column } }),
                });
                embeds.set(extras.panel, embed);
            },
        };
        return h("div.sm-result-body", null, window.ScimapViews.grid(cell, ctx, run, figs, hooks));
    }

    // A step's numbers as a sortable table: `{columns: [{key, label, num}], rows}`.
    /** A cluster's suggested name, muted, with its top suggestions on hover (ScimapUi.names); null without. */
    function nameTag(record, opts) {
        const N = window.ScimapUi && window.ScimapUi.names;
        return N && record ? N.tag(record, opts) : null;
    }

    /** The one small label beside suggested names: inferred, name them yourself. */
    function inferredNote() {
        const N = window.ScimapUi && window.ScimapUi.names;
        return N ? h("p.sm-name-line", null, N.inferred()) : null;
    }

    /** Clustering: each cluster's suggested name (tl.nameClusters) in a compact table after the plots. Over six
     *  clusters the rows run down two tables side by side (one under 880 px, the CSS); over 24 the first 24 show,
     *  the rest one click away. */
    function namesTable(cell, ctx, body) {
        const N = window.ScimapUi && window.ScimapUi.names;
        if (!N || !(body.names || []).length) return null;
        const column = body.column || body.label;
        // The plot's colours: the step's own data carries them (`body.colors`, a subset's column the main lookup
        // lacks), else the page's lookup.
        const lookup = ctx.colorOf(column);
        const stored = body.colors || {};
        const colorOf = (id, i) => stored[String(id)] || lookup(id, i);
        const nameOf = ctx.nameOf(column, cell.data_id || "main");
        const cats = (body.groups || []).map((g) => String(g.id));
        const row = (r) => {
            const rec = nameOf(r.cluster) || { name: r.name, tier: r.tier, top: (r.candidates || []).map((c) => [c.name, c.confidence]),
                note: null };
            // The markers behind the suggestion; an Unknown or a mixture has none of its own.
            const first = (!NO_TYPE_TIERS.has(r.tier) && (r.candidates || [])[0]) || {};
            return h("tr", null,
                h("td", null, h("span.sm-swatch-id", null,
                    h("span.sm-swatch", { style: { background: colorOf(r.cluster, cats.indexOf(String(r.cluster))) } }), r.cluster)),
                h("td", null, N.tag(rec, { bare: true, className: "is-cell" })),
                h("td.is-muted", null, (first.support || []).slice(0, 3).join(", ") || "—"),
                h("td.is-num", null, n(r.nCells)),
                h("td.is-num.is-muted", null, r.images && r.images.of ? r.images.agree + " of " + r.images.of : "—"),
                // The stability check's call for this cluster, once it ran (the neighborhoods table's words).
                checked ? clusterStable(r.stable) : null);
        };
        // Left out until a stability check named the clusters, as the neighborhoods table does.
        const checked = Boolean(body.stable_checked);
        const table = (records) => h("table.sm-table", null,
            h("thead", null, h("tr", null, h("th", null, "Cluster"), h("th", null, "Suggestion"), h("th", null, "Markers"),
                h("th.is-num", null, "Cells"), h("th.is-num", { "data-tooltip": "Images that agree on the name, of those with the cluster" }, "Images"),
                checked ? h("th", { "data-tooltip": "Holds together: a reseeded run keeps most of its cells together, and "
                    + "they are not closer to another cluster. Partly: keeps some. Not re-found: does not keep them together, "
                    + "so it may come from the clustering rather than the cells. Sits between: many of its cells are closer "
                    + "to another cluster. Hover a word for its numbers." }, "Stable") : null)),
            h("tbody", null, records.map(row)));
        const local = ctx.local(cell.id);
        const all = body.names;
        const CAP = 24;
        const shown = local.namesAll || all.length <= CAP ? all : all.slice(0, CAP);
        const half = shown.length > 6 ? Math.ceil(shown.length / 2) : shown.length;
        const parts = half < shown.length ? [shown.slice(0, half), shown.slice(half)] : [shown];
        const more = all.length > CAP ? h("button.sm-link.sm-names-more", { type: "button",
            onclick: () => { local.namesAll = !local.namesAll; ctx.rerender(cell.id); } },
        local.namesAll ? "Show fewer" : "Show all " + all.length) : null;
        // Split in two only where both halves fit side by side (a container query on the card, the CSS): stacked,
        // the halves repeated the header over columns that no longer lined up. Narrow, it is one table.
        return h("div.sm-stack.sm-names-table" + (parts.length > 1 ? ".is-split" : ""), null,
            h("div.sm-stack-head", null, h("span.sm-section-label", null, "Suggested names"), N.inferred()),
            parts.length > 1 ? h("div.sm-names-cols", null, parts.map(table)) : null,
            h("div.sm-names-one", null, table(shown)), more);
    }

    /** Name groups: each new label, the groups it was named from and its cells, as the Suggested names table --
     *  two tables side by side over six labels (one under 880 px), the first 24 then Show all. */
    function mappingTable(cell, ctx, body) {
        const column = body.column;
        const eff = (shownRun(cell) || {}).effective || {};
        const source = (eff.inputs || {}).source || (cell.params || {}).source;
        const lookup = ctx.colorOf(column);
        const lookupFrom = ctx.colorOf(source);
        const own = body.colors || {};
        const from = body.source_colors || {};
        const counts = new Map((body.groups || []).map((g) => [String(g.id), g.count]));
        const labels = Object.keys(body.mapping);
        const entries = labels.map((to, i) => ({ to, from: (body.mapping[to] || []).map(String),
            color: own[to] || lookup(to, i), count: counts.get(String(to)) }));
        const fromSwatch = (g, i) => from[g] || lookupFrom(g, i);
        const row = (e) => h("tr", null,
            h("td", null, h("span.sm-swatch-id", null, h("span.sm-swatch", { style: { background: e.color } }), e.to)),
            h("td", null, h("span.sm-map-from", null, e.from.map((g) => h("span.sm-map-chip", null,
                h("span.sm-swatch", { style: { background: fromSwatch(g, Number(g)) } }), g)))),
            h("td.is-num", null, e.count === undefined ? "—" : n(e.count)));
        const table = (list) => h("table.sm-table", null,
            h("thead", null, h("tr", null, h("th", null, "Label"), h("th", null, "From"), h("th.is-num", null, "Cells"))),
            h("tbody", null, list.map(row)));
        const local = ctx.local(cell.id);
        const CAP = 24;
        const shown = local.mapAll || entries.length <= CAP ? entries : entries.slice(0, CAP);
        const half = shown.length > 6 ? Math.ceil(shown.length / 2) : shown.length;
        const parts = half < shown.length ? [shown.slice(0, half), shown.slice(half)] : [shown];
        const more = entries.length > CAP ? h("button.sm-names-more", { type: "button",
            onclick: () => { local.mapAll = !local.mapAll; ctx.rerender(cell.id); } },
        local.mapAll ? "Show fewer" : "Show all " + entries.length) : null;
        return h("div.sm-stack.sm-names-table.sm-map-table" + (parts.length > 1 ? ".is-split" : ""), null,
            h("div.sm-stack-head", null, h("span.sm-section-label", null, "Mapping")),
            parts.length > 1 ? h("div.sm-names-cols", null, parts.map(table)) : null,
            h("div.sm-names-one", null, table(shown)), more);
    }

    function plainTable(cell, ctx, table) {
        const local = ctx.local(cell.id);
        const sort = local.plainSort || null;
        const rows = table.rows.slice();
        if (sort) {
            rows.sort((a, b) => {
                const x = a[sort.i], y = b[sort.i];
                if (x === y) return 0;
                if (x === null || x === undefined) return 1;
                if (y === null || y === undefined) return -1;
                return (typeof x === "number" && typeof y === "number" ? x - y
                    : String(x).localeCompare(String(y), undefined, { numeric: true })) * sort.dir;
            });
        }
        const limit = local.plainAll ? rows.length : 200;
        // A small p is never a plain 0.
        const said = (v, digits) => v.toLocaleString(undefined, Math.abs(v) < 1 ? { maximumSignificantDigits: digits } : { maximumFractionDigits: Math.abs(v) >= 100 ? 0 : 2 });
        const fmt = (v) => v === null || v === undefined ? "—" : typeof v !== "number" ? String(v) : v === 0 ? "0"
            // 0.0496 is not said as 0.05.
            : v > 0 && v < 0.0001 ? "< 0.0001" : Math.abs(v - 0.05) < 0.0005 && v !== 0.05 ? said(v, Number(v.toPrecision(3)) === 0.05 ? 5 : 3) : said(v, 2);
        // A p is read at three digits first, as the step's line and its plot read it (headlines.p_text): 0.3748 is 0.38 on all.
        const isP = (c) => /^(plain_)?p(adj|val(_adj)?)?$/.test((c || {}).key || "");
        const head = h("tr", null, table.columns.map((c, i) => h("th.is-sortable" + (c.num ? ".is-num" : ""), {
            "aria-sort": sort && sort.i === i ? (sort.dir > 0 ? "ascending" : "descending") : null,
            onclick: () => { local.plainSort = { i, dir: sort && sort.i === i ? -sort.dir : (c.num ? -1 : 1) }; ctx.rerender(cell.id); },
        }, c.label + (sort && sort.i === i ? (sort.dir > 0 ? " ↑" : " ↓") : ""))));
        // Find markers: each group's suggested name beside its id (Clustering's, ScimapUi.names).
        const groupAt = cell.tool === "markers" ? table.columns.findIndex((c) => c.key === "group") : -1;
        const source = groupAt >= 0 ? (((shownRun(cell) || {}).effective || {}).inputs || {}).source : null;
        const nameOf = source && ctx.nameOf ? ctx.nameOf(source, cell.data_id || "main") : () => null;
        const named = groupAt >= 0 && rows.some((r) => nameOf(r[groupAt]));
        const body = h("tbody", null, rows.slice(0, limit).map((r) => h("tr", null,
            r.map((v, i) => h("td" + (table.columns[i] && table.columns[i].num ? ".is-num" : ""), null,
                // A p of 0.00001 is not 0.
                !isP(table.columns[i]) || typeof v !== "number" ? fmt(v) : v === 0 ? "< 0.0001" : fmt(Number(v.toPrecision(3)) === 0.05 ? v : Number(v.toPrecision(3))),
                i === groupAt && named ? nameTag(nameOf(v), { focusable: false }) : null)))));
        return h("div.sm-stack", null, named ? inferredNote() : null,
            h("div.sm-plain-scroll", null, h("table.sm-table", null, h("thead", null, head), body)),
            rows.length > limit ? h("button.sm-btn-link", { type: "button", onclick: () => { local.plainAll = true; ctx.rerender(cell.id); } },
                "Show all " + n(rows.length) + " rows") : null);
    }

    // Common cell types a panel can name from its markers, for a first set of
    // rules. A marker matches by name, ignoring case and punctuation.
    const STARTERS = [
        { name: "Immune cells", pos: [["CD45"]] },
        { name: "T cells", pos: [["CD3", "CD3E"]] },
        { name: "CD4 T cells", parent: "T cells", pos: [["CD4"]] },
        { name: "CD8 T cells", parent: "T cells", pos: [["CD8", "CD8A"]] },
        { name: "Regulatory T cells", parent: "CD4 T cells", pos: [["FOXP3"]] },
        { name: "B cells", pos: [["CD20", "MS4A1", "CD19"]] },
        { name: "Macrophages", pos: [["CD68", "CD163"]] },
        { name: "Epithelial cells", pos: [["PANCK", "ECAD", "KRT", "CK"]] },
        { name: "Endothelial cells", pos: [["CD31", "PECAM1"]] },
        { name: "Stromal cells", pos: [["SMA", "ASMA", "ACTA2"]] },
    ];

    function starterRules(markers, gated) {
        const key = (m) => String(m).toUpperCase().replace(/[^A-Z0-9]/g, "");
        const byKey = new Map(markers.map((m) => [key(m), m]));
        const usable = (m) => !gated || gated.has(m);
        const rules = [];
        STARTERS.forEach((st) => {
            const pos = st.pos.map((alts) => alts.map((a) => byKey.get(key(a))).find((m) => m && usable(m))).filter(Boolean);
            if (pos.length !== st.pos.length) return;
            const parent = st.parent && rules.some((r) => r.name === st.parent) ? st.parent : "all";
            if (st.parent && parent === "all") return;
            rules.push({ parent, name: st.name, pos, neg: [] });
        });
        // Immune is a parent only when something sits inside it; on its own it
        // would swallow every T and B cell.
        return rules.filter((r) => r.name !== "Immune cells");
    }

    // -- Strict rules (SCIMAP Pro's tl.autoPhenotype(workflow=)) -------------------------------------------
    // The Cell Type Builder draws this step (scimapBuilder.js): Match markers, Automatic or Custom, and the
    // builder on the sheet. The table below is the sc.phenotype engine's, for notebooks made before strict rules
    // and for a SCIMAP Pro without tl.autoPhenotype(workflow=).

    function strictWhyNot(ctx) {
        return (ctx.status && ctx.status.needs && ctx.status.needs.strict_rules) || (window.ScimapApi.needs || {}).strict_rules || "";
    }

    // Cell types from gates: one row per cell type, read top to bottom.
    function rulesEditor(cell, ctx, values) {
        if (values.engine === "strict" && !strictWhyNot(ctx)) return window.ScimapBuilder.step(cell, ctx, values);
        const U = window.ScimapUi;
        const stains = stainsOf(ctx);
        const markers = ((ctx.work && ctx.work.markers) || []).filter((m) => !stains.has(m));
        const gated = new Set(cell.gated || []);
        const rules = (values.rules || []).map((r) => ({ parent: r.parent || "all", name: r.name || "",
            pos: (r.pos || []).slice(), neg: (r.neg || []).slice() }));
        const save = (soon) => { values.rules = rules; ctx.setParams(cell.id, { rules: rules.map((r) => ({ ...r })) }, soon); };
        const repaint = () => { save(true); ctx.rerender(cell.id, true); };
        const pickField = (rule, key, title) => {
            const f = U.field({ label: title, onOpen: (anchor) => U.pickList(anchor, {
                title, noun: "markers", multiple: true, allowEmpty: true, value: rule[key].slice(),
                items: markers.map((m) => ({ value: m, label: m + (gated.has(m) ? "" : " · no gate") })),
                onChange: (v) => { rule[key] = v.slice(); f.set(v.length ? v.join(", ") : "None", v.length > 1 ? v.length : null); save(true); } }) });
            f.set(rule[key].length ? rule[key].join(", ") : (key === "pos" ? "Choose markers" : "None"), rule[key].length > 1 ? rule[key].length : null);
            return f.node;
        };
        const rows = rules.map((rule, i) => {
            const parents = ["all"].concat(rules.slice(0, i).map((r) => r.name).filter(Boolean));
            const parentField = U.field({ label: "Inside", onOpen: (anchor) => U.pickList(anchor, {
                title: "Inside", noun: "cell types", value: rule.parent,
                items: parents.map((p) => ({ value: p, label: p === "all" ? "All cells" : p })),
                onChange: (v) => { rule.parent = v; repaint(); } }) });
            parentField.set(rule.parent === "all" ? "All cells" : rule.parent);
            const name = h("input.sm-ui-text-input", { type: "text", value: rule.name, placeholder: "Cell type",
                "aria-label": "Cell type name", spellcheck: "false", autocomplete: "off" });
            name.addEventListener("change", () => { rule.name = name.value.trim(); save(true); });
            const missing = rule.pos.concat(rule.neg).filter((m) => !gated.has(m));
            return h("div.sm-rule-row", { role: "row" },
                h("span.sm-rule-cell", { role: "cell" }, parentField.node),
                h("label.sm-ui-text.sm-rule-cell", { role: "cell" }, name),
                h("span.sm-rule-cell", { role: "cell" }, pickField(rule, "pos", "Positive for")),
                h("span.sm-rule-cell", { role: "cell" }, pickField(rule, "neg", "Negative for")),
                h("span.sm-rule-cell.sm-rule-tools", { role: "cell" },
                    missing.length ? h("span.sm-rule-warn", { "data-tooltip": "No gate yet for " + missing.join(", ") + ". Set it in Gating." }, icon("warning", "xs")) : null,
                    iconButton("x", "Remove this row", () => { rules.splice(i, 1); repaint(); })));
        });
        const head = h("div.sm-rule-row.is-head", { role: "row" },
            h("span", { role: "columnheader" }, "Inside"), h("span", { role: "columnheader" }, "Cell type"),
            h("span", { role: "columnheader" }, "Positive for"), h("span", { role: "columnheader" }, "Negative for"), h("span"));
        const add = button("Add a cell type", { icon: "plus", onclick: () => { rules.push({ parent: "all", name: "", pos: [], neg: [] }); repaint(); } });
        const starters = starterRules(markers, gated.size ? gated : null);
        const start = !rules.length && starters.length ? button("Start with common cell types", { kind: "quiet", icon: "tag",
            onclick: () => { rules.push(...starters); repaint(); } }) : null;
        if (start) start.setAttribute("data-tooltip", starters.map((r) => r.name).join(", "));
        const upgrade = !strictWhyNot(ctx) ? h("p.sm-rules-status", null, "These rules average marker scores (sc.phenotype). ",
            h("button.sm-btn-link", { type: "button", onclick: () => { values.engine = "strict"; ctx.setParams(cell.id, { engine: "strict" }, true); ctx.rerender(cell.id, true); } },
                "Use strict rules")) : null;
        return h("div.sm-rules", null,
            h("p.sm-rules-intro", null, "Each row names a cell type by the markers it is positive, or negative, for, using your gates. ",
                "Rows are read top to bottom; a row inside another refines it. A cell no row fits stays Unknown."),
            upgrade,
            gated.size ? null : h("p.sm-rules-warn", null, icon("warning", "xs"), " No gates are set yet. Set them in Gating, then come back."),
            rules.length ? h("div.sm-rule-table", { role: "table", "aria-label": "Cell type rules" }, head, rows) : null,
            h("div.sm-rules-actions", null, add, start));
    }

    function compositionTable(cell, ctx, body) {
        const stored = body.colors || {}, lookup = ctx.colorOf(body.column);
        const colorOf = (id, i) => stored[String(id)] || lookup(id, i);
        const nameOf = ctx.nameOf ? ctx.nameOf(body.column, cell.data_id || "main") : () => null;
        const named = body.categories.some((c) => nameOf(c));
        const local = ctx.local(cell.id);
        const sort = local.sort || { key: "count", dir: -1 };
        const items = body.categories.map((c, i) => ({ id: c, i, count: body.pooled_counts[i], pct: body.pooled_pcts[i] }));
        items.sort((a, b) => sort.key === "id" ? a.id.localeCompare(b.id, undefined, { numeric: true }) * sort.dir : (a[sort.key] - b[sort.key]) * sort.dir);
        const th = (label, k, isNum) => h("th.is-sortable" + (isNum ? ".is-num" : ""), {
            onclick: () => { local.sort = { key: k, dir: sort.key === k ? -sort.dir : (k === "id" ? 1 : -1) }; ctx.rerender(cell.id); },
            "aria-sort": sort.key === k ? (sort.dir > 0 ? "ascending" : "descending") : null,
        }, label + (sort.key === k ? (sort.dir > 0 ? " ↑" : " ↓") : ""));
        const pooledNote = body.split ? "over every " + (body.split_noun || "group") + " and image; cells counted, not patients"
            : body.images.length > 1 ? "cells counted, not patients" : "";
        const shares = h("div.sm-stack", { style: { maxWidth: "520px" } },
            h("div.sm-stack-head", null, h("span.sm-section-label", null, body.images.length > 1 ? "All images together" : "Every cell"),
                h("span.sm-section-note", null, pooledNote)),
            h("table.sm-table", null,
                h("thead", null, h("tr", null, th("Group", "id"), th("Cells", "count", true), th("%", "pct", true))),
                h("tbody", null, items.map((it) => h("tr", null,
                    h("td", null, h("span.sm-swatch-id", { style: { fontSize: "12px" } },
                        h("span.sm-swatch", { style: { background: colorOf(it.id, it.i) } }), it.id, nameTag(nameOf(it.id)))),
                    h("td.is-num", null, n(it.count)), h("td.is-num.is-muted", null, pct(it.pct)))))),
            named ? inferredNote() : null);
        // Split by ROIs, neighborhoods or aggregates: SCIMAP Pro's enrichment table beside the shares.
        const enrichment = body.enrichment && body.enrichment.table;
        if (!enrichment) return shares;
        const against = (body.contract || {}).reference;
        const tested = [h("div.sm-stack-head", null, h("span.sm-section-label", null, against ? "Against " + against : "Against the whole image")),
            plainTable(cell, ctx, enrichment)];
        // Tested across the patients, it leads: the shares of all cells are beside the question.
        return body.regions ? h("div.sm-stack", null, tested, shares) : h("div.sm-stack", null, shares, tested);
    }

    // The numbers behind a step, as CSV.
    function setCsv(cell, ctx, body) {
        const local = ctx.local(cell.id);
        local.csv = null;
        if (cell.tool === "composition" && body.images) {
            // Split by another column: a row per value of it.
            const rows = body.split ? (body.rows || []) : body.images;
            local.csv = () => P().csv("composition.csv", [body.split || "image"].concat(body.categories),
                rows.map((row, i) => [row].concat(body.pcts[i])));
        } else if ((cell.tool === "distance" || cell.tool === "interaction") && body.grids_csv) {
            // Every image's grid: the server has them, the page does not (a thousand images is megabytes).
            local.csv = () => { window.location.href = window.ScimapApi.gridsCsvUrl(ctx.nb.id, cell.id); };
        } else if (body.composition && body.groups) {
            local.csv = () => P().csv("neighborhoods.csv", ["neighborhood"].concat(body.composition.kinds),
                body.groups.map((g, i) => [g.id].concat(body.composition.fractions[i])));
        }
    }

    // The "Suggested next" row: the server's list for this step (graph.yaml's
    // `next` edges, then SCIMAP Pro's recipe order on counts data), each
    // `{tool, why}`. A guided analysis leads with its own "Next: Step 5"
    // (scimapWorkflow.js).
    /** Whether step `c` already is suggestion `n`: its tool, and the settings the suggestion comes with (Cell composition
     *  by image is not yet Cell composition split by the ROIs). */
    function isNext(c, n) {
        const given = c.params || {};
        const same = (a, b) => JSON.stringify([].concat(a === undefined || a === null ? [] : a)) === JSON.stringify([].concat(b));
        return c.tool === n.tool && Object.entries(n.params || {}).every(([k, v]) => same(given[k], v));
    }

    function nextSteps(cell, ctx) {
        if (ctx.guidedActive && ctx.guidedActive()) return [];
        return ((ctx.view.next_by_cell || {})[cell.id] || []).filter((n) => {
            const id = n.tool;
            const a = ctx.view.availability[id];
            // In a guided analysis a tool that opens later is not suggested yet.
            if (ctx.locked && ctx.locked(id)) return false;
            // Nor one the notebook has already, on the same data: added after this step, or a finished one before it.
            // A subset's own: only a step on its cells answers what follows it.
            if (cell.tool === "subset") return a && a.enabled && ctx.tools[id] && !ctx.nb.cells.some((c) => isNext(c, n) && c.data_id === "d_" + cell.id);
            const has = (c) => isNext(c, n) && (c.created_at > cell.created_at
                || (c.state === "done" && (c.data_id || "main") === (cell.data_id || "main") && c.tool !== cell.tool));
            return a && a.enabled && ctx.tools[id] && !ctx.nb.cells.some(has);
        });
    }

    function nextPart(cell, ctx) {
        const steps = nextSteps(cell, ctx);
        if (!steps.length) return null;
        // With settings of its own it is said as its question: a second "Cell composition" does not say what is new.
        const named = (id, params, ask) => (params && ask ? ask : ctx.tools[id].name);
        const fold = h("button.sm-btn.sm-btn-dashed.sm-next-fold", { type: "button", "aria-haspopup": "menu",
            // A suggestion may carry the new step's settings (ROIs: Cell composition split by them).
            onclick: (e) => ctx.menu(e.currentTarget, steps.map(({ tool: id, why, params, ask }) => ({ label: named(id, params, ask), icon: ctx.tools[id].icon || "plus",
                title: why || null, onSelect: () => ctx.addTool(id, params || {}, cell.id) }))) }, "Next ▾");
        return h("div.sm-next", null, h("span.sm-next-label", null, "Suggested next"),
            steps.map(({ tool: id, why, params, ask }) => h("button.sm-btn.sm-btn-dashed.sm-next-step", { type: "button", "data-guide": "next:" + id,
                title: why || ctx.tools[id].name, onclick: () => ctx.addTool(id, params || {}, cell.id) },
                "+ " + named(id, params, ask))), fold);
    }

    /** What comes after a step, drawn under it and outside its card: the
     *  guided Next block, or (Custom) the suggested next steps. Shown on a
     *  folded step too: folding Prepare once hid the way on. */
    function after(cell, ctx, foot) {
        let part = foot || null;
        const busy = cell.state === "running" || cell.state === "queued";
        // Custom's suggestions under an open step only: a column of folded
        // steps each with its own "Next" was clutter.
        const last = (ctx.nb.cells || [])[ctx.nb.cells.length - 1] === cell;
        // ROIs and Subset fold once they ran: the way on is under the row while it is the last step.
        const open = !cell.collapsed || (last && ["regions", "subset"].includes(cell.tool));
        if (!part && !busy && open && cell.state !== "failed" && shownRun(cell)) part = nextPart(cell, ctx);
        return part ? h("div.sm-cell-after", { "data-after": cell.id }, part) : null;
    }

    // -- Check quality's checks ----------------------------------------------------
    //
    // The step names the checks it will make on this data on one line (server: notebooks.quality_plan), and while it
    // runs the same line ticks off as the run reports the check under way (`job.progress.check`). After the run the
    // card (scimapQc.js) lists the ones that found cells.

    const qualityPlans = new Map(); // cellId -> {key, plan, asked}

    function qualityPlanOf(cell, ctx, then) {
        // Planned again when the settings change or a step before it ran again (the data it reads may differ).
        const before = (ctx.nb.cells || []).filter((c) => c.created_at < cell.created_at)
            .map((c) => ((c.run && c.run.run_id) || "")).join(",");
        const key = JSON.stringify(cell.params || {}) + "|" + before;
        let entry = qualityPlans.get(cell.id);
        if (entry && entry.key === key) {
            if (entry.plan) return entry.plan;
            entry.waiting.push(then);
            return null;
        }
        entry = { key, plan: null, waiting: [then] };
        qualityPlans.set(cell.id, entry);
        window.ScimapApi.qualityPlan(ctx.nb.id, cell.id).then((r) => {
            entry.plan = (r && r.plan) || { checks: [] };
        }).catch(() => { entry.plan = { checks: [] }; }).then(() => {
            entry.waiting.splice(0).forEach((fn) => fn && fn(entry.plan));
        });
        return null;
    }

    /** Before the run: "Runs 6 checks" and their names on one line, what each does on hover. */
    function qualityPlan(cell, ctx) {
        const node = h("div.sm-qr-card-plan", { "aria-live": "polite" });
        const paint = (plan) => {
            node.textContent = "";
            const checks = (plan && plan.checks) || [];
            if (!checks.length || !window.ScimapQc) { node.hidden = true; return; }
            node.hidden = false;
            const rows = checks.map((c) => ({ title: c.title, text: c.text, state: "planned" }));
            if (plan.slide) rows.push({ title: "Slide effect", text: "Compares the images, said as a note", state: "planned" });
            node.append(h("p.sm-qr-card-count", null, h("strong", null, "Runs " + rows.length + " check" + (rows.length === 1 ? "" : "s")),
                h("span.sm-muted", null, " · nothing is deleted until you review")), window.ScimapQc.checkLine(rows));
        };
        const plan = qualityPlanOf(cell, ctx, paint);
        if (plan) paint(plan);
        else node.hidden = true;
        return node;
    }

    const qualitySeen = new Map(); // cellId -> {started, seen: Set, at}

    /** While the run goes: the same line, each name done, current or waiting. */
    function qualityRunning(cell, ctx) {
        const node = h("div.sm-qr-card-run");
        let job = cell.job || {}, planned = null;
        const paint = (plan) => {
            planned = plan;
            node.textContent = "";
            const checks = (plan && plan.checks) || [];
            if (!checks.length || !window.ScimapQc) return;
            let entry = qualitySeen.get(cell.id);
            if (!entry || entry.started !== job.started_at) {
                entry = { started: job.started_at, seen: new Set(), at: null };
                qualitySeen.set(cell.id, entry);
            }
            const now = (job.progress || {}).check;
            if (now && checks.some((c) => c.key === now)) { entry.seen.add(now); entry.at = now; }
            // Every check that runs before the current one is done, sampled or not (the plan's run order).
            const order = (plan.order && plan.order.length ? plan.order : checks.map((c) => c.key));
            const at = order.indexOf(entry.at);
            const done = (key) => entry.seen.has(key) || (at > 0 && order.indexOf(key) > -1 && order.indexOf(key) < at);
            node.append(window.ScimapQc.checkLine(checks.map((c) => ({ title: c.title,
                state: c.key === entry.at ? "current" : done(c.key) ? "done" : "waiting" })), "Checks, as they run"));
        };
        const plan = qualityPlanOf(cell, ctx, paint);
        if (plan) paint(plan);
        return { node, update: (next) => { job = next || job; if (planned) paint(planned); } };
    }

    // -- states ----------------------------------------------------------------

    // A running step: one line, its counts and time when the run reports them
    // (scimapProgress.js).
    function progress(cell, ctx) {
        // Stop is the footer's (runningBar). Check quality adds its checklist under the line, ticked as it runs.
        if (window.ScimapProgress && cell.tool === "quality") {
            const checks = qualityRunning(cell, ctx);
            const both = document.createDocumentFragment();
            both.append(window.ScimapProgress.line(cell, ctx, { actions: false, onJob: checks.update }), checks.node);
            return both;
        }
        if (window.ScimapProgress) return window.ScimapProgress.line(cell, ctx, { actions: false });
        const job = cell.job || {};
        const started = job.started_at ? job.started_at * 1000 : Date.now();
        const elapsed = h("span", null, clock((Date.now() - started) / 1000) + " elapsed");
        ctx.ticker(cell.id, () => { elapsed.textContent = clock((Date.now() - started) / 1000) + " elapsed"; });
        return h("div.sm-progress", null,
            h("div.sm-progress-line", null, h("span", null, job.stage || "Starting"), elapsed),
            h("span.sm-bar"),
            h("div.sm-progress-actions", null,
                button("Cancel", { icon: "stop", onclick: () => ctx.cancel(cell.id) }),
                h("span", null, "Stops after the current stage. Earlier results stay as they are.")));
    }

    /** Whether a failed step's Retry is its footer's primary: a plain refusal (scimapError.js), not a choice to
     *  make first (a name clash, shared data, the Starter limit), not a study-size refusal (running again
     *  changes nothing), not the Gate step (its save is in its own view). */
    function retryInBar(cell, ctx) {
        if (cell.state !== "failed" || cell.tool === "gate" || !window.ScimapError || !ctx.ws) return false;
        const err = (cell.run && cell.run.error) || {};
        const reason = err.detail && err.detail.reason;
        if (reason === "clash" || (reason === "shared" && cell.tool === "prepare")) return false;
        if (err.code === "license_required" && reason === "limit_exceeded") return false;
        return err.code !== "too_few_samples";
    }

    // POWER-USER-R5-06: a refused comparison offers another grouping, not a bare "Settings".
    // The Gate step has no settings form (its head has no cog either).
    function failSettings(cell, ctx) {
        if (cell.tool === "gate") return null;
        const err = (cell.run && cell.run.error) || {};
        return button(cell.tool === "prepare" ? "Edit the setup" : err.code === "too_few_samples" ? "Change the grouping" : "Settings",
            { icon: "cog", onclick: () => openSettings(cell, ctx) });
    }

    function failNote(cell) {
        return shownRun(cell) ? "Nothing was written. The previous result is still shown below." : "Nothing was written.";
    }

    /** A failed step's footer: what was (not) written, Settings, and Retry as the primary. */
    function failedBar(cell, ctx) {
        const settings = failSettings(cell, ctx);
        if (settings) settings.classList.add("sm-btn-quiet");
        return stepBar(cell, ctx, { next: false, hint: shownRun(cell) ? "Nothing was written; the previous result is below." : "Nothing was written.",
            quiet: [settings], primary: runButton("Retry", () => ctx.run(cell.id), { icon: "refresh" }) });
    }

    function failure(cell, ctx) {
        const err = (cell.run && cell.run.error) || {};
        const local = ctx.local(cell.id);
        if (err.detail && err.detail.reason === "clash") return clashChoice(cell, ctx, err.detail.clash || {});
        if (err.detail && err.detail.reason === "shared" && cell.tool === "prepare") return sharedPrepare(cell, ctx, err);
        if (err.code === "license_required" && err.detail && err.detail.reason === "limit_exceeded") {
            const cap = err.detail.max_cells || 100000;
            return h("div.sm-failure", null,
                h("p", null, h("strong", null, "Over the Starter limit. "), "This table has ",
                    h("strong", null, n(err.detail.n_cells) + " cells"), ". Starter analyzes up to " + n(cap) + "."),
                h("p", { style: { color: "var(--text-secondary)" } }, "Nothing was " + (cell.tool === "prepare" ? "converted" : "run") +
                    ". You can add a license, start a trial, or work on a random sample of " + n(cap) +
                    " cells for now. A sample is recorded with its seed, so the same cells come back in an export."),
                h("div.sm-failure-actions", null,
                    button("Add license", { kind: "primary", icon: "key", onclick: () => ctx.openLicence() }),
                    button("Start a 30-day trial", { icon: "external", onclick: () => ctx.startTrial() }),
                    cell.tool === "prepare" ? button("Sample " + n(cap) + " cells", { onclick: () => ctx.run(cell.id, { sample: cap }) })
                        : button("Prepare a sample instead", { onclick: () => ctx.focusPrepare() })));
        }
        // The refusal's own heading, message and way forward (scimapError.js):
        // `data_settings` opens Edit data settings, `workflow` Custom analysis.
        if (window.ScimapError && ctx.ws) {
            const shown = Object.assign({ cell: cell.id }, err, {
                title: err.title || {
                    interrupted: "Plexora was closed while this step ran",
                }[err.code] || window.ScimapError.TITLES[err.code] || "The step did not finish",
            });
            // Retry, Settings and "Nothing was written" are the step's footer's (`failedBar`) when it holds Retry;
            // the block keeps the refusal and its own way forward, never a second primary.
            const inBar = retryInBar(cell, ctx);
            // What a script printed before it failed, in the block printed output has (`sm-printed`), under the error.
            const printed = cell.tool === "python" && err.detail && typeof err.detail.printed === "string" && err.detail.printed.trim()
                ? h("div.sm-printed-before", null, h("div.sm-printed-label", null, "Printed before the error"),
                    h("pre.sm-details.sm-printed", { "aria-label": "Printed before the error", tabindex: "0" }, err.detail.printed)) : null;
            return h("div.sm-failure.has-err", null, window.ScimapError.node(shown, {
                // A study-size refusal: running again changes nothing, so its way forward leads.
                ws: ctx.ws, where: "step", retry: err.code === "too_few_samples" || inBar ? null : () => ctx.run(cell.id),
                quietAction: inBar,
                // Every failure's message closes (2026-12-11): the step reads as before the attempt.
                extra: (inBar ? [] : [sharesInstead(cell, ctx, err), failSettings(cell, ctx)]).concat([button("Dismiss", { class: "sm-btn-sm",
                    onclick: () => ctx.op({ op: "dismiss_failure", id: cell.id }) })]).filter(Boolean),
                note: inBar ? null : failNote(cell),
            }), printed);
        }
        const title = {
            license_required: "SCIMAP Pro's license does not allow this run.",
            precondition_missing: "Something this step reads is missing.",
            interrupted: "Plexora was closed while this step ran.",
            not_installed: "SCIMAP Pro is not installed here.",
        }[err.code] || "The step did not finish.";
        return h("div.sm-failure", null,
            h("p", null, h("strong", null, title + " "), err.message && err.message !== title ? err.message : ""),
            err.detail && err.detail.traceback ? h("button.sm-advanced", { type: "button", style: { margin: 0 },
                "aria-expanded": String(!!local.details), onclick: () => { local.details = !local.details; ctx.rerender(cell.id); } },
            icon("chevR"), "Details from SCIMAP Pro") : null,
            local.details && err.detail && err.detail.traceback ? h("pre.sm-details", null, err.detail.traceback) : null,
            h("div.sm-failure-actions", null,
                button("Retry", { kind: "primary", icon: "refresh", onclick: () => ctx.run(cell.id) }),
                cell.tool === "gate" ? null : button("Settings", { icon: "cog", onclick: () => openSettings(cell, ctx) }),
                button("Dismiss", { class: "sm-btn-sm", onclick: () => ctx.op({ op: "dismiss_failure", id: cell.id }) }),
                h("span", null, shownRun(cell) ? "Nothing was written. The previous result of this step is still shown below."
                    : "Nothing was written.")));
    }

    /** Owner D1 (mock-up M7): the step's result name is already in the data
     *  and is not its own. Overwrite (default) or Keep both as a new step. */
    function clashChoice(cell, ctx, clash) {
        const local = ctx.local(cell.id);
        const pick = local.clash || "overwrite";
        const over = clash.kind === "imported" ? "The imported column is kept as version 0 and can be restored."
            : clash.kind === "notebook" ? "“" + clash.source + "” reads the new values too."
                : "The " + clash.source + " step's column is replaced.";
        const opts = [["overwrite", "Overwrite", over],
            ["keep_both", "Keep both", h("span", null, "Save as ", h("code", null, clash.keep_both))]];
        return h("div.sm-failure.sm-clash", null,
            h("p", null, h("strong", null, "The column "), h("code", null, clash.name),
                h("strong", null, " already exists"), " (" + (clash.from || "") + ")."),
            h("div.sm-set-options", { role: "radiogroup", "aria-label": "Column already present" },
                opts.map(([id, title, sub]) => h("button.sm-set-option" + (pick === id ? ".is-on" : ""), {
                    type: "button", role: "radio", "aria-checked": String(pick === id), "data-choice": id,
                    onclick: () => { local.clash = id; ctx.rerender(cell.id); } },
                h("span.sm-set-radio" + (pick === id ? ".is-on" : ""), { "aria-hidden": "true" }),
                h("span.sm-set-option-text", null, h("strong.sm-set-option-title", null, title),
                    h("span.sm-set-option-facts", null, sub))))),
            h("div.sm-failure-actions", null,
                button("Run", { kind: "primary", icon: "play", onclick: () => { delete local.clash; ctx.run(cell.id, pick === "keep_both" ? { on_clash: pick, keep_as: clash.keep_both } : { on_clash: pick }); } }),
                h("span", null, "Nothing was written yet.")));
    }

    /** Prepare again on data other notebooks share resets their results too. */
    function sharedPrepare(cell, ctx, err) {
        return h("div.sm-failure", null,
            h("p", null, h("strong", null, "Shared data. "), err.message || ""),
            h("div.sm-failure-actions", null,
                button("Make own copy", { kind: "primary", onclick: () => ctx.ownCopy() }),
                button("Prepare again anyway", { kind: "warn", onclick: () => ctx.run(cell.id, { confirm: true }) }),
                h("span", null, "Nothing was written.")));
    }

    /** Keep both (BEGINNER-R4-01): this step writes a new column; the steps
     *  that read the original keep reading it. */
    function keptBothNote(cell) {
        const kept = cell.kept_both;
        if (!kept) return null;
        const n = (kept.readers || []).length;
        return h("div.sm-scope-note", { role: "note" }, h("span.sm-dot"),
            h("span.sm-banner-text", null, "Kept both: " + (n ? (n === 1 ? "1 later step still reads " : n + " later steps still read ") :
                "the original stays as ") + kept.name + "."));
    }

    /** BEGINNER-R4-02: the imported column this step overwrote is kept as version 0. */
    function importedNote(cell, ctx) {
        const kept = cell.imported;
        if (!kept) return null;
        return h("div.sm-scope-note", { role: "note" }, h("span.sm-dot"),
            h("span.sm-banner-text", null, "The imported " + kept.name + " is kept as version 0."),
            button("Put it back", { class: "sm-btn-sm", onclick: () => ctx.restoreImported(cell.id) }));
    }

    function staleBanner(cell, ctx) {
        // A data setting that changed is the head's small pill, not a banner.
        if (cell.stale && cell.stale.kind === "data") return null;
        const text = h("span.sm-stale-text", { "data-tooltip": "This result was computed before; nothing is recomputed until you choose to." },
            cell.stale.reason || "An input changed.");
        // The step it reads from now writes another name (server/lineage.py derive).
        const moved = cell.derived && cell.derived.switch;
        if (moved) {
            return h("div.sm-stale", { role: "status" }, icon("warning"), text,
                button("Keep " + moved.from, { onclick: () => ctx.op({ op: "keep", id: cell.id }) }),
                button("Switch to " + moved.to, { kind: "warn", onclick: () =>
                    ctx.op({ op: "switch", id: cell.id, from: moved.from, to: moved.to }) }));
        }
        // Another notebook on this shared file changed it: a rerun would change
        // theirs back, so the action is this notebook's own copy (BEGINNER-R4-03).
        // From an imported .scimap file: only a run here makes it this data's.
        if (cell.stale.kind === "imported") {
            return h("div.sm-stale", { role: "status" }, icon("warning"), text,
                button("Run", { kind: "warn", icon: "play", onclick: () => ctx.run(cell.id) }));
        }
        if (cell.derived && cell.derived.elsewhere) {
            return h("div.sm-stale", { role: "status" }, icon("warning"), text,
                button("Keep as is", { onclick: () => ctx.op({ op: "keep", id: cell.id }) }),
                button("Make own copy", { kind: "warn", onclick: () => ctx.ownCopy() }));
        }
        // No Keep where nothing is stored to keep: a summary step whose input
        // moved (ARCHITECTURE-R5-03), or an old result another step wrote over.
        const keep = !(cell.derived && cell.derived.keep === false);
        return h("div.sm-stale", { role: "status" }, icon("warning"), text,
            keep ? button("Keep as is", { onclick: () => ctx.op({ op: "keep", id: cell.id }) }) : null,
            button("Run again", { kind: "warn", icon: "refresh", onclick: () => ctx.run(cell.id) }));
    }

    function collapsedSub(cell, ctx) {
        if (cell.tool === "prepare") return window.ScimapPrepare.subtitle(ctx);
        if (cell.chips && cell.chips.length) return cell.chips.slice(0, 3).join(" · ");
        return ctx.tools[cell.tool].summary;
    }

    function queuedSub(cell, ctx) {
        const job = cell.job || {};
        if (!job.ahead) return "Starts in a moment";
        const running = ctx.view.running.find((j) => j.status === "running");
        if (running && running.cell_id) {
            return "Starts when step " + num(ctx.index(running.cell_id)) + " finishes";
        }
        return job.ahead === 1 ? "Waiting for one step" : "Waiting for " + job.ahead + " steps";
    }

    // -- the whole step -------------------------------------------------------

    /** A step, with its native selects swapped for the plugin's searchable
     *  menu (scimapPicker.js): the select stays as the value. */
    /** A comparison that can leave its small group out can also show the shares without a test. */
    function sharesInstead(cell, ctx, err, after) {
        const d = err.detail || {};
        return d.describe && d.enough ? button("Show shares without a test", { class: "sm-btn-sm", onclick: () => {
            window.ScimapError.act({ kind: "add_step", target: "composition" }, ctx.ws, err);
            if (after) after();
        } }) : null;
    }

    /** C8 (PRINCIPLES-21, UX-R2-02): a refusal of this step (a run, Run all,
     *  an edit) stays on it, role alert, until dismissed or the step runs. */
    function stepNotice(cell, ctx) {
        const local = ctx.local(cell.id);
        if (!local.notice || !ctx.ws || !ctx.ws.noticeNode) return null;
        const dismiss = () => { local.notice = null; ctx.rerender(cell.id); };
        // POWER-USER-R5-06: a comparison refused for too few samples offers another grouping beside the
        // descriptive route its action adds.
        const more = local.notice.code === "too_few_samples"
            ? [sharesInstead(cell, ctx, local.notice, dismiss), button("Change the grouping", { icon: "cog", class: "sm-btn-sm", onclick: () => { dismiss(); openSettings(cell, ctx); } })].filter(Boolean) : [];
        return ctx.ws.noticeNode(Object.assign({ cell: cell.id }, local.notice), dismiss, more);
    }

    function render(...args) {
        const section = renderStep(...args);
        const [cell, ctx] = args;
        // A guided step, once done: the Next block, under it and outside its card
        // (`smAfter`, which the page places after the step), folded or not.
        // Before that, where it stands, what follows and Skip are its footer's (`stepBar`, owner 2026-12-06).
        const foot = section && ctx.stepFoot ? ctx.stepFoot(cell) : null;
        const isNext = Boolean(foot && foot.classList && foot.classList.contains("is-next"));
        if (section && !section.classList.contains("is-settings")) section.smAfter = after(cell, ctx, isNext ? foot : null);
        if (section && window.ScimapPicker) window.ScimapPicker.upgrade(section, { theme: "light" });
        return section;
    }

    /** A step's body before it has run, or with its settings open: the settings, then the footer. Prepare,
     *  Name groups, Regions and Subset draw their own bodies; each hands back its footer (`stepBar`) last. */
    function configureBody(cell, ctx) {
        if (cell.tool === "prepare") return window.ScimapPrepare.manager(cell, ctx);
        if (cell.tool === NAMES_TOOL) return mappingBody(cell, ctx);
        if (cell.tool === "regions") return window.ScimapRegions.form(cell, ctx);
        if (cell.tool === "subset") return window.ScimapSubset.form(cell, ctx);
        return form(cell, ctx, {}).filter(Boolean);
    }

    function renderStep(cell, ctx) {
        const tool = ctx.tools[cell.tool];
        if (!tool) {
            return h("section.sm-cell", { "data-cell": cell.id }, h("div.sm-cell-head", null,
                h("h2.sm-cell-title", null, "Unknown step"), h("span.sm-spacer"), deleteButton(cell, ctx)));
        }
        const local = ctx.local(cell.id);
        const run = shownRun(cell);
        const busy = cell.state === "running" || cell.state === "queued";
        if (busy) local.settings = false;
        const settings = !!local.settings && !busy;
        const configure = !settings && (cell.state === "idle" || (cell.state === "cancelled" && !run));
        const classes = ["sm-cell"];
        // The Gate step has no settings to run: idle is its normal state, not one waiting for Run.
        if ((configure && cell.tool !== "gate") || settings) classes.push("is-configure");
        if (settings) classes.push("is-settings");
        if (cell.state === "failed") classes.push("is-failed");
        if (cell.state === "outdated") classes.push("is-outdated");
        const open = settings || (!cell.collapsed && cell.state !== "queued");
        if (open) classes.push("is-open");
        const section = h("section." + classes.join("."), { "aria-label": "Step " + ctx.index(cell.id) + ", " + tool.name + (settings ? ", settings" : ""), "data-cell": cell.id });
        if (settings) {
            // Settings take the whole step until they close; the step's
            // results fold away and come back as they were.
            section.append(head(cell, ctx, { settings: true }));
            const said = stepNotice(cell, ctx);
            if (said) section.append(said);
            section.append(...configureBody(cell, ctx));
            return section;
        }
        let sub = "";
        const opts = {};
        // One line, folded or open (owner review r1: "Shared with the image viewer").
        if (cell.tool === "gate" && cell.state !== "queued") sub = "Shared with the image viewer";
        else if (cell.state === "queued") sub = queuedSub(cell, ctx);
        else if (configure && cell.tool === NAMES_TOOL) {
            // A draft keeps its progress when folded.
            opts.draftText = "Draft";
            opts.progress = true;
        } else if (cell.collapsed) sub = collapsedSub(cell, ctx);
        else if (cell.tool === "prepare" && run) sub = window.ScimapPrepare.subtitle(ctx);
        else if (cell.tool === "prepare" && configure) sub = "Choose the data, describe the samples, make the working AnnData";
        else if (run && cell.chips && cell.chips.length) {
            sub = cell.chips.join(" · ") + (cell.tool === "umap" && run.effective && run.effective.kwargs && run.effective.kwargs.useGraph ? " · reuses the neighbor graph" : "");
        }
        // QA-R5-07: after a failed or cancelled attempt the head names the result on show.
        if (cell.showing && run && !configure && cell.state !== "queued") opts.showing = cell.showing;
        opts.sub = sub;
        const top = head(cell, ctx, opts);
        // The whole head folds and unfolds the step; its own controls keep theirs.
        if (cell.state !== "queued") {
            top.classList.add("is-toggle");
            top.addEventListener("click", (e) => {
                if (e.target.closest("button, a, input, select, textarea, label, [role=menu]")) return;
                if (window.getSelection && String(window.getSelection()).length) return;
                e.stopPropagation();
                fold(cell, ctx);
            });
        }
        section.append(top);
        const said = stepNotice(cell, ctx);
        if (said) section.append(said);
        if (cell.collapsed && cell.state !== "queued") {
            // A folded step opens from anywhere on it; its own buttons keep theirs.
            section.classList.add("is-folded");
            section.addEventListener("click", (e) => {
                if (e.target.closest("button, a, input, select, textarea, [role=menu]")) return;
                fold(cell, ctx, false);
            });
        }
        if (!open) return section;
        if (local.history && cell.versions && cell.tool !== "prepare") section.append(...window.ScimapHistory.panel(cell, ctx));
        const scope = scopeNote(cell, ctx);
        if (scope) section.append(scope);
        const slide = slideBefore(cell, ctx);
        if (slide) section.append(slide);
        const stopped = interruptedNote(cell, ctx);
        if (stopped) section.append(stopped);
        const both = keptBothNote(cell);
        if (both) section.append(both);
        const imported = importedNote(cell, ctx);
        if (imported) section.append(imported);

        // The structure every step shares (owner, 2026-12-06): head, notes, settings, More settings and
        // Advanced, the footer; a finished step: head, result, footer. A running step: its progress line, then the
        // footer with Stop and the primary saying "Running…", where Run was pressed.
        if (cell.state === "running") {
            // Its images are being gated right under it (scimapLive.js): that view says how far it is.
            if (cell.live) return section;
            const said = regateLine(cell, ctx);
            if (said) section.append(said);
            section.append(progress(cell, ctx), runningBar(cell, ctx));
            return section;
        }
        regateLine(cell, ctx);   // a finished recompute lets its note go
        if (cell.state === "failed") {
            // A refusal just now says it; the failure before it would say an older thing under it.
            if (!ctx.local(cell.id).notice) section.append(failure(cell, ctx));
            if (retryInBar(cell, ctx)) section.append(failedBar(cell, ctx));
        }
        if (cell.tool === "gate") {
            // Always the gating view: its run is a save, not a result to show.
            section.append(window.ScimapGate.body(cell, ctx));
            return section;
        }
        if (configure) {
            section.append(...configureBody(cell, ctx));
            return section;
        }
        if (!run) return section;
        if (cell.state === "outdated" && cell.stale) {
            const banner = staleBanner(cell, ctx);
            if (banner) section.append(banner);
        }
        // A result an older Plexora made, which nothing could check: never
        // plain Done (ARCHITECTURE-R5-06). Under the head, so the head keeps
        // its settings; the title bar offers Re-run the notebook.
        if (cell.state === "done" && cell.derived && cell.derived.verified === false) {
            section.append(h("div.sm-legacy-row", null, h("span.sm-legacy-chip",
                { "data-tooltip": "Made before Plexora recorded what each step read, so it cannot tell whether this result is current." },
                icon("history", "xs"), "Made by an older Plexora · run again to check")));
        }
        if (cell.tool === "regions") {
            const pending = window.ScimapRegions.pendingBanner(cell, ctx);
            if (pending) section.append(pending);
            // What the step uses and the way back to the sheet, above its result.
            if (!cell.collapsed) section.append(window.ScimapRegions.summary(cell, ctx));
        }
        if (cell.tool === "subset") {
            // Its result is data, not a figure: what it kept and the way onto it, then its footer.
            section.append(...window.ScimapSubset.done(cell, ctx));
            return section;
        }
        if (cell.tool === "prepare") {
            section.append(...window.ScimapPrepare.done(cell, ctx));
            return section;
        }
        // data-guide-state: whether the figures are in yet, the one signal a
        // guide pointing at a plot has that the result is on screen.
        const slot = h("div.sm-result", { "data-guide-state": "pending" });
        // Held at the height it last had while the figures come, so a step
        // that re-renders (a collapse, a poll) does not shrink and regrow.
        if (local.height) slot.style.minHeight = local.height + "px";
        else if ((ctx.tools[cell.tool] || {}).plots) slot.append(h("div.sm-headline", null, h("p.sm-unit", null, "Drawing the figures…")));
        section.append(slot);
        // A finished step's footer goes under its result, at the bottom of the card (owner, 2026-12-06): the
        // figure starts right under the head. View in tissue, Rerun; Regions adds Edit ROIs.
        if (cell.state !== "failed") {
            section.append(doneBar(cell, ctx, cell.tool === "regions" ? { quiet: [window.ScimapRegions.editButton(cell, ctx)] } : null));
        }
        Promise.all([ctx.result(cell.id, run.run_id),
            // The views on offer and the panels the step shows; a UMAP's
            // embedding is drawn by the page, so nothing is drawn for it here.
            ctx.figures(cell.id, run.run_id)]).then(([body, figs]) => {
            slot.innerHTML = "";
            if (cell.tool === "quality" && window.ScimapQc && cell.state === "done") {
                // Check quality: the count, where its QC review stands and the way into it; the plots folded.
                slot.append(window.ScimapQc.card(cell, ctx, body, () => resultBody(cell, ctx, body, figs, run)));
                requestAnimationFrame(() => {
                    if (!slot.isConnected) return;
                    slot.style.minHeight = "";
                    local.height = slot.offsetHeight;
                    slot.dataset.guideState = "ready";
                });
                return;
            }
            // The plots first, then the words that read them (owner, 2026-12-05).
            const drawn = resultBody(cell, ctx, body, figs, run);
            if (drawn) slot.append(drawn);
            const line = headline(cell, body, ctx);
            if (line) slot.append(line);
            if (line && drawn) line.classList.add("is-under");
            requestAnimationFrame(() => {
                if (!slot.isConnected) return;
                slot.style.minHeight = "";
                local.height = slot.offsetHeight;
                slot.dataset.guideState = "ready";
            });
        }).catch((err) => {
            slot.dataset.guideState = "failed";
            slot.innerHTML = "";
            slot.style.minHeight = "";
            slot.append(h("div.sm-failure", null, h("p", null, err.message),
                h("div.sm-failure-actions", null, button("Run again", { onclick: () => ctx.run(cell.id) }))));
        });
        return section;
    }

    return { render, shownRun, isNext, nextSteps, nextPart, statePill, canDelete, deleteButton, openSettings, failure, rulesEditor, scopeWords,
        nameTable, stepBar, runButton, opensButton, viewTissueButton, actionLabel, slideBlock,
        recompute, regating, editGatesButton, fieldNote, umPerPx, inUm, inPx, needs };
})();
