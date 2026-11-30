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

    // What a beginner does next, after each step (the "Suggested next" row).
    const NEXT = {
        prepare: ["quality", "cluster", "celltypes"],
        quality: ["cluster", "celltypes"],
        celltypes: ["composition", "distance", "neighborhoods"],
        cluster: ["markers", "umap", "composition"],
        markers: ["name_groups", "expression"],
        name_groups: ["composition", "distance", "neighborhoods"],
        umap: ["markers", "name_groups"],
        composition: ["compare", "distance"],
        expression: ["name_groups", "composition"],
        distance: ["interaction", "neighborhoods"],
        interaction: ["neighborhoods", "distance"],
        neighborhoods: ["name_groups", "compare"],
        compare: ["composition"],
    };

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

    function head(cell, ctx, opts) {
        const tool = ctx.tools[cell.tool];
        const run = shownRun(cell);
        const label = run && run.effective ? run.effective.label : null;
        const local = ctx.local(cell.id);
        const parts = [
            h("span.sm-cell-num", null, num(ctx.index(cell.id))),
            icon(tool.icon),
            h("h2.sm-cell-title", null, tool.name),
        ];
        if (opts.settings) {
            // Settings take the step: the head says so and offers the way back.
            parts.push(h("span.sm-cell-sub", null, cell.tool === "prepare" ? "Settings · the projects, their samples and the working file"
                : "Settings · changes make a new version when you run"));
            const cog = iconButton("cog", "Close settings", (e) => { e.stopPropagation(); openSettings(cell, ctx); });
            cog.classList.add("sm-cog", "is-on");
            cog.setAttribute("aria-pressed", "true");
            parts.push(h("span.sm-spacer"), cog);
            parts.push(button("Close settings", { icon: "x", class: "sm-btn-sm",
                onclick: () => { local.settings = false; ctx.rerender(cell.id, true); } }));
            return h("div.sm-cell-head", null, parts);
        }
        if (label && cell.tool !== "prepare" && cell.tool !== "composition" && cell.tool !== "expression") {
            parts.push(h("span.sm-code-chip", null, label));
        }
        if (cell.tool === "prepare" && ctx.work.exists) parts.push(h("span.sm-code-chip", null, ctx.work.file));
        const chip = dataChip(cell, ctx);
        if (chip) parts.push(chip);
        // The version chip: this step's history.
        if (cell.versions && cell.tool !== "prepare") {
            const current = cell.version || cell.versions;
            parts.push(h("button.sm-version" + (local.history ? ".is-open" : ""), { type: "button",
                "aria-label": "History, version " + current + " of " + cell.versions, "aria-expanded": String(!!local.history),
                title: "History", onclick: (e) => { e.stopPropagation(); local.history = !local.history; if (local.history && cell.collapsed) ctx.op({ op: "set_collapsed", id: cell.id, collapsed: false }); ctx.rerender(cell.id, true); } },
            "v" + current, icon(local.history ? "chevD" : "history", "xs")));
        }
        // The settings in short; where the head has no room it gives way, and
        // the title still says it on hover.
        parts.push(h("span.sm-cell-sub", { "data-tooltip": opts.sub && opts.sub.length > 30 ? opts.sub : null }, opts.sub || ""));
        if (opts.sub) parts[2].setAttribute("data-tooltip", opts.sub);
        // The TV: view this step in the image viewer -- until the step has a
        // result, whose footer row offers View in tissue (one action, once).
        const viewable = canView(cell, ctx);
        const hasFoot = Boolean(run) && cell.tool !== "prepare" && ["done", "outdated"].includes(cell.state);
        const tv = hasFoot ? null : h("button.sm-icon-btn.sm-tv", {
            type: "button",
            "aria-label": "View in tissue",
            title: viewable.ok ? "View in tissue" : viewable.why,
            disabled: !viewable.ok || null,
            onclick: () => ctx.viewInViewer(cell.id, imageBody()),
        }, icon("tv"));
        if (tv) parts.push(tv);
        // Prepare's settings are the setup, reached from its menu and the top
        // bar's Data settings; a cog here as well was the same thing twice.
        if (cell.state !== "running" && cell.state !== "queued" && cell.tool !== "gate" && cell.tool !== "prepare" && cell.run) {
            const cog = iconButton("cog", "Settings", (e) => { e.stopPropagation(); openSettings(cell, ctx); });
            cog.classList.add("sm-cog");
            parts.push(cog);
        }
        let pill = statePill(cell.state, opts);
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
                () => ctx.op({ op: "set_collapsed", id: cell.id, collapsed: !cell.collapsed })));
        }
        if (cell.state !== "queued") {
            const menu = iconButton("dots", "Step menu", (e) => stepMenu(e.currentTarget, cell, ctx));
            parts.push(menu);
        }
        return h("div.sm-cell-head", null, parts);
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
        const chip = h("button.sm-data-chip" + (mine !== "main" ? ".is-subset" : "") + (!entry || entry.missing ? ".is-missing" : ""), {
            type: "button", "aria-label": "Data: " + name + ". Choose other data",
            "data-tooltip": cell.tool === "subset" ? "The data this subset is made from" : "The data this step works on",
            onclick: (e) => {
                e.stopPropagation();
                ctx.menu(e.currentTarget, data.filter((d) => d.id !== madeHere).map((d) => ({
                    label: d.name + (d.n_cells ? " · " + n(d.n_cells) + " cells" : "") + (d.missing ? " · file missing" : ""),
                    icon: d.id === mine ? "check" : (d.kind === "main" ? "table" : "filter"),
                    disabled: d.id === mine,
                    onSelect: () => ctx.op({ op: "set_data", id: cell.id, data_id: d.id }),
                })));
            } }, icon(mine === "main" ? "table" : "filter", "xs"), h("span", null, name));
        return chip;
    }

    /** The actions a result offers next (Check quality: leave the flagged cells out). */
    function followups(cell, ctx) {
        const offers = cell.followups || [];
        // On a current result only: flags that are out of date would build a stale subset.
        if (!offers.length || cell.state !== "done") return null;
        return offers.map((offer) => {
            const text = h("span.sm-banner-text", null, "Leave the flagged cells out of the steps that follow.");
            const act = button(offer.label, { class: "sm-btn-sm", onclick: async () => {
                const id = await ctx.addTool(offer.tool, offer.params, cell.id);
                if (id && offer.run) ctx.run(id);
            } });
            if (offer.count && window.ScimapSubset) {
                window.ScimapSubset.count(ctx, cell.id, offer.count).then((a) => {
                    const left = a.of - a.count;
                    if (!left) {
                        // A subset of every cell would only copy the data.
                        text.textContent = "No cells were flagged.";
                        act.remove();
                        return;
                    }
                    text.textContent = n(left) + " of " + n(a.of) + " cells flagged. Leave them out of the steps that follow; "
                        + n(a.count) + " stay. Nothing is deleted.";
                }).catch(() => null);
            }
            return h("div.sm-followups", null, icon(offer.tool === "subset" ? "filter" : "plus"), text, act);
        });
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
        return { ok: true };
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
        if (cell.state !== "running" && cell.state !== "queued") {
            items.push({ label: "Settings", icon: "cog", onSelect: () => openSettings(cell, ctx) });
        }
        if (cell.versions && cell.tool !== "prepare") {
            items.push({ label: "History", icon: "history", onSelect: () => { ctx.local(cell.id).history = true; ctx.rerender(cell.id, true); } });
        }
        items.push({ label: "View in tissue", icon: "tv", disabled: !canView(cell, ctx).ok,
                     onSelect: () => ctx.viewInViewer(cell.id, imageBody()) });
        // A guided step's introduction, again.
        const about = ctx.aboutStep ? ctx.aboutStep(cell) : null;
        if (about) items.push({ label: "About this step", icon: "info", onSelect: about });
        // A step whose tool has a guide of its own can be walked through
        // here, starting at what this step has not done yet.
        const guide = window.ScimapGuide;
        if (guide && guide.has(cell.tool)) {
            items.push({ label: "Guide me through " + (ctx.tools[cell.tool] || {}).name, icon: "compass",
                         onSelect: () => guide.forCell(cell) });
        }
        items.push({ sep: true });
        items.push({ label: "Move up", icon: "up", disabled: ctx.index(cell.id) <= 1,
                     onSelect: () => ctx.op({ op: "move_cell", id: cell.id, to: ctx.index(cell.id) - 2 }) });
        items.push({ label: "Move down", icon: "down", disabled: ctx.index(cell.id) >= ctx.nb.cells.length,
                     onSelect: () => ctx.op({ op: "move_cell", id: cell.id, to: ctx.index(cell.id) }) });
        items.push({ label: cell.collapsed ? "Expand" : "Collapse", icon: cell.collapsed ? "expand" : "collapse",
                     onSelect: () => ctx.op({ op: "set_collapsed", id: cell.id, collapsed: !cell.collapsed }) });
        items.push({ label: "Duplicate", icon: "copy",
                     onSelect: () => ctx.addTool(cell.tool, cell.params, cell.id) });
        items.push({ sep: true });
        items.push({ label: "Delete step", icon: "trash", danger: true, hint: "D D", disabled: !canDelete(cell, ctx),
                     onSelect: () => ctx.deleteStep(cell.id) });
        ctx.menu(anchor, items);
    }

    // -- fields ----------------------------------------------------------------

    // A field shown only for one choice of another ("Resolution" for Leiden)
    // reads that other field's value, or its default when it was never set.
    function visible(field, values, fields) {
        if (!field.show_if) return true;
        return Object.entries(field.show_if).every(([k, v]) => {
            const other = (fields || []).find((f) => f.name === k);
            return (values[k] ?? (other ? other.default : null)) === v;
        });
    }

    function fieldControl(field, cell, ctx, values, refresh) {
        const set = (value, immediate) => {
            values[field.name] = value;
            ctx.setParams(cell.id, { [field.name]: value }, immediate);
            if (field.kind === "segmented" || field.kind === "column") refresh();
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
                const mount = h("div.sm-slider");
                new window.PlexoraSlider(mount, { min: field.min, max: field.max, step: field.step,
                    value: Number(value), label: field.label,
                    onInput: (v) => set(Number(v)), onChange: (v) => set(Number(v), true) });
                return h("div.sm-form-control", { style: { maxWidth: "440px" } }, mount);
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
            return h("div.sm-form-control", { style: { maxWidth: "440px" } }, range, out);
        }
        case "number":
        case "seed": {
            const input = h("input.sm-input.is-number", { type: "number", "aria-label": field.label,
                value: String(value ?? ""), min: field.min ?? null, max: field.max ?? null, step: field.step ?? 1,
                placeholder: field.placeholder || null, style: { width: field.kind === "seed" ? "80px" : "96px" } });
            // D10: a UMAP with no seed says so, quietly, beside the field.
            const warn = field.warn_empty ? h("span.sm-form-help.sm-seed-warn", { hidden: value !== null && value !== undefined && value !== "" }, field.warn_empty) : null;
            input.addEventListener("change", () => {
                if (warn) warn.hidden = input.value !== "";
                set(input.value === "" ? null : Number(input.value), true);
            });
            return h("div.sm-form-control", null, input,
                field.unit ? h("span.sm-form-unit", null, unitText(field, ctx, Number(input.value))) : null, warn);
        }
        case "label": {
            // Filled with the name the run will use (unique among the data's
            // columns), so the result's name is never a surprise; typing over
            // it keeps the typed name, and clearing it goes back to the default.
            const fallback = ctx.defaultLabel(cell) || "";
            const input = h("input.sm-input.is-mono", { "aria-label": field.label, value: values.label || fallback,
                placeholder: fallback, style: { width: "280px" }, spellcheck: "false" });
            input.classList.toggle("is-default", !values.label);
            input.addEventListener("change", () => {
                const v = input.value.trim();
                if (!v) input.value = fallback;
                input.classList.toggle("is-default", !v || v === fallback);
                set(v && v !== fallback ? v : null, true);
            });
            return input;
        }
        case "column": {
            const choices = (cell.choices && cell.choices[field.name]) || [];
            // A chosen or pinned column the data no longer holds is shown as
            // it is, never swapped for another (QA-DATA-11).
            const bad = (cell.invalid || []).find((i) => i.field === field.name);
            if (!choices.length && !bad) return h("span.sm-form-help", null, "Nothing to choose yet");
            const fallback = (cell.choice_defaults && cell.choice_defaults[field.name]) || choices[choices.length - 1];
            const current = bad ? bad.value : value && choices.includes(value) ? value
                : (field.optional ? ((cell.confirm && cell.confirm[field.name]) || "") : fallback);
            const items = (field.optional ? [{ value: "", label: "Automatic" }] : [])
                .concat(bad ? [{ value: bad.value, label: bad.value + " (gone)" }] : [])
                .concat(choices.map((c) => ({ value: c, label: c })));
            const pick = pickField(field.label, items, current, (v) => set(v || null, true));
            const pinned = (cell.pinned || []).includes(field.name) && !bad;
            if (!bad && !pinned) return pick;
            // Beside the picker in the field's own row (an extra wrapper would
            // drop the picker below the label's first line).
            return [pick,
                bad ? h("span.sm-form-help.is-bad.sm-field-error", { role: "alert" }, bad.reason)
                    : h("span.sm-form-help.sm-pin-note", { "data-tooltip": "Chosen at the first run; later columns do not change it" }, "Default")];
        }
        case "layer": {
            const layers = (ctx.work && ctx.work.layers) || [];
            const label = (l) => l === "raw" ? "raw (originals, logged on the fly)" : l === "log" ? "log (log1p values)" : l === "X" ? "X" + (ctx.work.x_logged ? " (logged)" : " (logged on the fly)") : l;
            const items = [{ value: "", label: "Automatic" }].concat(layers.map((l) => ({ value: l, label: label(l) })));
            return pickField(field.label, items, value && layers.includes(value) ? value : "", (v) => set(v || null, true));
        }
        case "markers":
            return markersControl(field, cell, ctx, values, set);
        case "toggle": {
            const sw = window.ScimapUi.toggle({ on: Boolean(value), label: field.label, onChange: (on) => set(on, true) });
            return sw.node;
        }
        case "text": {
            const input = h("input.sm-input", { type: "text", "aria-label": field.label, value: value || "",
                placeholder: field.placeholder || "", style: { width: "220px" }, spellcheck: "false" });
            input.addEventListener("change", () => set(input.value.trim() || null, true));
            return input;
        }
        default:
            return null;
        }
    }

    /** The notebook's one dropdown (ScimapUi.pickList) for a single choice in a form. */
    function pickField(label, items, value, onChange) {
        const U = window.ScimapUi;
        const shown = (v) => { const it = items.find((x) => x.value === v); return it ? it.label : (v || "Automatic"); };
        const field = U.field({ label, onOpen: (anchor) => U.pickList(anchor, { title: label, noun: "choices", items, value,
            onChange: (v) => { value = v; field.set(shown(v)); onChange(v); } }) });
        field.set(shown(value));
        field.node.classList.add("is-mono", "sm-form-pick");
        return field.node;
    }

    function unitText(field, ctx, value) {
        const sizes = Object.values((ctx.work && ctx.work.pixel_size) || {}).filter(Boolean);
        if (field.unit === "px" && sizes.length && sizes.every((s) => s === sizes[0]) && value) {
            return "px · " + (value * sizes[0]).toFixed(1) + " µm at " + window.ScimapFormat.pixel(sizes[0]);
        }
        return field.unit;
    }

    const NUCLEAR = /(dna|dapi|hoechst|nucle|^h3$|draq|sytox)/i;

    function markersControl(field, cell, ctx, values, set) {
        const all = (ctx.work && ctx.work.markers) || [];
        const chosen = values[field.name] && values[field.name].length ? values[field.name]
            : all.filter((m) => !NUCLEAR.test(m));
        const left = all.length - chosen.length;
        const summary = h("span", { style: { fontSize: "13px", color: "var(--sm-ink)" } }, chosen.length + " of " + all.length);
        const out = all.filter((m) => !chosen.includes(m));
        const note = h("span.sm-form-help", null,
            values[field.name] && values[field.name].length ? (out.length && out.length <= 3 ? out.join(", ") + " left out" : "chosen by hand")
                : (left ? (out.length <= 3 ? out.join(", ") + " left out" : "nuclear and background channels left out") : "every marker"));
        // The notebook's one list picker: it applies as it changes, and the
        // step is drawn again once it closes.
        let changed = false;
        const choose = button("Choose", {
            onclick: (e) => ctx.chooseMarkers(e.currentTarget, all, chosen, (picked) => {
                changed = true;
                set(picked.length === all.filter((m) => !NUCLEAR.test(m)).length &&
                    picked.every((m) => !NUCLEAR.test(m)) ? null : picked, true);
                summary.textContent = picked.length + " of " + all.length;
            }, () => { if (changed) ctx.rerender(cell.id); }),
        });
        return h("div.sm-form-control", null, summary, note, choose);
    }

    // C8 (UX-R2-03): every field's help is drawn, segmented ones included,
    // and tied to its control (aria-describedby). C9: an automatic value says
    // what it resolves to and where that comes from (`cell.auto`).
    function faceValue(f, v) {
        if (f.kind === "toggle") return v ? "on" : "off";
        if (f.kind === "segmented") { const c = (f.choices || []).find((x) => x[0] === v); return c ? c[1] : String(v); }
        return String(v);
    }

    function fieldRow(f, cell, ctx, values, refresh) {
        const id = "sm-help-" + cell.id + "-" + f.name;
        const auto = cell.auto && cell.auto[f.name] && (values[f.name] === undefined || values[f.name] === null || values[f.name] === "")
            ? h("span.sm-form-help.sm-auto-note", { "data-auto": f.name }, cell.auto[f.name]) : null;
        const help = f.help ? h("span.sm-form-help", { id }, f.help) : null;
        const control = fieldControl(f, cell, ctx, values, refresh);
        if (help) [].concat(control).forEach((n) => {
            if (!n || !n.setAttribute) return;
            const target = n.matches && n.matches("[role=radiogroup], input, button") ? n : n.querySelector && n.querySelector("[role=radiogroup], input, button");
            if (target) target.setAttribute("aria-describedby", id);
        });
        return [h("span.sm-form-label", null, f.label),
            h("div.sm-form-control", { "data-guide": "field:" + f.name }, control, auto, help)];
    }

    function form(cell, ctx, opts) {
        const tool = ctx.tools[cell.tool];
        const local = ctx.local(cell.id);
        const values = Object.assign({}, cell.params || {});
        const wrap = h("div");
        const refresh = () => {
            wrap.innerHTML = "";
            wrap.append(...build());
        };
        const build = () => {
            const common = tool.fields.filter((f) => !f.group && !["mapping", "groups", "rules"].includes(f.kind) && visible(f, values, tool.fields));
            const advanced = tool.fields.filter((f) => f.group === "advanced" && visible(f, values, tool.fields));
            const out = [];
            if (cell.confirm) out.push(confirmStrip(cell, ctx));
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
                const toggle = h("button.sm-more", { type: "button", "aria-expanded": String(Boolean(local.more)),
                    onclick: () => {
                        local.more = !local.more;
                        body.hidden = !local.more;
                        toggle.setAttribute("aria-expanded", String(local.more));
                    } }, icon("chevR", "xs"), h("span", null, "More settings"),
                h("span.sm-more-count", null, advanced.length + (advanced.length === 1 ? " setting" : " settings")));
                // C9 (PRINCIPLES-25): a folded setting that differs from its
                // own default (a new-step default such as flagging edge
                // cells, or 20 distance shuffles) is said on the card face.
                const set = advanced.filter((f) => !["label", "markers", "layer"].includes(f.kind) &&
                    values[f.name] !== undefined && values[f.name] !== null && values[f.name] !== "" && values[f.name] !== f.default);
                const face = set.length && !local.more ? h("div.sm-face-set", { role: "note" },
                    h("span", null, set.map((f) => f.label + ": " + faceValue(f, values[f.name])).join(" · ")),
                    h("button.sm-ui-link", { type: "button", onclick: () => toggle.click() }, "Change")) : null;
                out.push(h("div.sm-more-wrap", null, face, toggle, body));
            }
            return out;
        };
        refresh();
        const row = runRow(cell, ctx, Object.assign({ runLabel: cell.run ? "Run as v" + (cell.next_version || 2) : "Run" }, opts));
        const blocked = (said) => {
            // Compare groups waits for its pre-filled choices to be confirmed (RC-5).
            const text = said || (cell.confirm ? "Confirm the comparison first" : null)
                || ((cell.invalid || []).length ? "Choose another column first" : null);
            const btn = row.querySelector(".sm-btn-primary");
            const hint = row.querySelector(".sm-hint");
            if (btn) btn.disabled = !!text;
            if (hint) {
                hint.textContent = text || (opts && opts.hint) || costText(cell);
                hint.classList.toggle("is-bad", !!text);
            }
        };
        const adv = window.ScimapAdvanced ? window.ScimapAdvanced.box(cell, ctx, blocked) : null;
        if (window.ScimapAdvanced) setTimeout(() => blocked(window.ScimapAdvanced.blockedText(cell, ctx)), 0);
        else if (cell.confirm || (cell.invalid || []).length) blocked(null);
        return [wrap, adv, row];
    }

    /** Compare groups' pre-filled choices, confirmed once before the first
     *  run: what is compared and what counts as one sample (PRINCIPLES-24). */
    function confirmStrip(cell, ctx) {
        const c = cell.confirm;
        return h("div.sm-confirm", { role: "group", "aria-label": "Confirm the comparison" },
            icon("compare", "xs"),
            h("span.sm-confirm-text", null, "Compare ", h("b", null, c.by), ", counting each ",
                h("b", null, c.replicate), " once."),
            h("span.sm-spacer"),
            button("Confirm", { class: "sm-btn-sm", onclick: () => ctx.op({ op: "set_params", id: cell.id,
                params: { by: c.by, replicate: c.replicate, confirmed: true } }) }));
    }

    /** BEGINNER-03: a step on wider data than the latest filter says so, with
     *  the way onto the filtered data. */
    function scopeNote(cell, ctx) {
        const note = cell.scope_note;
        if (!note) return null;
        return h("div.sm-scope-note", { role: "note" }, h("span.sm-dot"),
            h("span.sm-banner-text", null, note.text),
            button("Use " + (note.name || "the filtered data"), { class: "sm-btn-sm",
                onclick: () => ctx.op({ op: "set_data", id: cell.id, data_id: note.data_id }) }));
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

    function runRow(cell, ctx, opts) {
        const o = opts || {};
        return h("div.sm-run-row", null,
            button(o.runLabel || "Run", { kind: "primary", icon: "play", onclick: () => ctx.run(cell.id),
                disabled: o.runDisabled || null }),
            o.secondary || button("Reset to defaults", { kind: "quiet", onclick: () => ctx.op({ op: "reset_params", id: cell.id }) }),
            null,
            h("span.sm-spacer"),
            h("span.sm-hint", null, o.hint || costText(cell)));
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
        if (!source) {
            table.textContent = "";
            return [box];
        }
        ctx.column(source).then((summary) => {
            table.textContent = "";
            table.append(nameTable(cell, ctx, summary, local, source));
        }).catch((err) => { table.textContent = err.message; });
        return [box];
    }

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

    function nameTable(cell, ctx, summary, local, source) {
        const U = window.ScimapUi;
        const names = Object.assign({}, cell.params.names || {});
        const colorOf = ctx.colorOf(source);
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
        };
        const combos = [];
        const statusOf = (row, g) => {
            const on = Boolean(String(names[g.id] || "").trim());
            row.classList.toggle("is-labeled", on);
            const st = row.querySelector(".sm-annot-status");
            st.querySelector(":scope > span").textContent = on ? "Labeled" : "Unlabeled";
        };
        const rows = shown.map((g, i) => {
            const markers = (summary.top_markers || [])[groups.indexOf(g)] || [];
            const row = h("div.sm-annot-row", { role: "row" });
            const combo = U.combo({ value: names[g.id] || "", placeholder: "Enter a name", label: "Name for " + g.id,
                suggest: () => knownLabels(ctx, names),
                onInput: (v) => { names[g.id] = v; statusOf(row, g); paintProgress(); },
                onCommit: () => ctx.setParams(cell.id, { names: Object.assign({}, names) }),
                onNav: (d) => { const next = combos[i + d]; if (next) next.focus(); } });
            combos.push(combo);
            const eye = h("button.sm-annot-eye" + (local.preview === g.id ? ".is-on" : ""), { type: "button",
                "aria-pressed": String(local.preview === g.id), disabled: !producer || null,
                "data-tooltip": producer ? (local.preview === g.id ? "Hide the preview" : "Where " + g.id + " is in the tissue")
                    : "This column came with the data: no tissue map here",
                onclick: () => { local.preview = local.preview === g.id ? null : g.id; ctx.rerender(cell.id); } }, icon("eye", "sm"));
            row.append(
                h("span.sm-annot-id", { role: "cell" }, h("span.sm-annot-dot", { style: { background: colorOf(g.id, groups.indexOf(g)) } }), h("b", null, g.id)),
                h("span.sm-annot-n", { role: "cell" }, n(g.count)),
                h("span.sm-annot-markers", { role: "cell" }, markers.slice(0, 3).map((m) => h("span.sm-marker-chip", null, m)),
                    markers.length ? null : h("span.sm-muted", null, "—")),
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
            h("span.sm-annot-markers", { role: "columnheader" }, icon("bars", "xs"), "Top markers",
                h("span.sm-ui-info", { tabindex: "0", "data-tooltip": "The markers highest in each cluster against the others" }, icon("info", "xs"))),
            h("span", { role: "columnheader" }, icon("tag", "xs"), "Name"),
            h("span.sm-annot-preview", { role: "columnheader" }, icon("eye", "xs"), "Preview"),
            h("span.sm-annot-status", { role: "columnheader" }, icon("check", "xs"), "Status"));
        const save = button("Save names", { kind: "primary", icon: "play", onclick: () => ctx.run(cell.id) });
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
        const more = groups.length > limit ? h("button.sm-btn-link.sm-annot-more", { type: "button",
            onclick: () => { local.showAll = true; ctx.rerender(cell.id); } }, "Show all " + groups.length + " groups") : null;
        const out = h("div.sm-annot-table", { role: "table", "aria-label": "Group names" }, head, rows.flat(), more,
            h("div.sm-annot-foot", null, save, clear, h("span.sm-annot-rule"),
                h("span.sm-annot-note", null, icon("info", "xs"), "The same name on several groups joins them. Writes a new column; ",
                    h("span.sm-mono", null, source), " stays as it is.")));
        paintProgress();
        return out;
    }

    // Where one cluster is: the producing step's tissue map, the other
    // clusters in grey. Drawn once per image, restyled per cluster.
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
    function headline(cell, body, ctx) {
        const parts = [];
        if (body.headline) {
            parts.push(h("p", null, h("strong", null, body.headline.strong), body.headline.rest || ""));
        }
        if (body.unit && body.unit.text) {
            parts.push(h("p.sm-unit" + (body.unit.hand ? ".is-hand" : ""), null, body.unit.text));
        }
        // C7: one interpretation line, labelled Hypothesis, and the way to the
        // step's reading help in the sidebar (scimapReading.js).
        const said = window.ScimapReading && ctx.readHelp
            ? window.ScimapReading.line(body.interpretation, () => ctx.readHelp(cell.id)) : null;
        if (said) parts.push(said);
        return parts.length ? h("div.sm-headline", null, parts) : null;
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
        if (tool === "composition") hooks.table = () => compositionTable(cell, ctx, body);
        else if (body.table) hooks.table = () => plainTable(cell, ctx, body.table);
        const out = [window.ScimapViews.grid(cell, ctx, run, figs, hooks)];
        if (body.mapping && body.groups) {
            const rows = Object.entries(body.mapping).map(([to, from]) => h("tr", null,
                h("td", null, to), h("td.is-muted", null, from.join(", "))));
            out.push(h("div.sm-stack", { style: { maxWidth: "520px" } }, h("span.sm-section-label", null, "Mapping"),
                h("table.sm-table", null, h("thead", null, h("tr", null, h("th", null, "Label"), h("th", null, "From"))), h("tbody", null, rows))));
        }
        const notMet = (body.sure && body.sure.not_met) || [];
        if (notMet.length) {
            // Strict rules: the cells a written rule kept from a type, by why and image.
            const rows = notMet.map((r) => h("tr", null, h("td", null, r.type), h("td.is-muted", null, r.why),
                h("td.is-muted", null, r.image), h("td.is-num", null, n(r.cells))));
            out.push(h("div.sm-stack", { style: { maxWidth: "640px" } }, h("span.sm-section-label", null, "Rules not met"),
                h("table.sm-table", null, h("thead", null, h("tr", null, h("th", null, "Cell type"), h("th", null, "Why"),
                    h("th", null, "Image"), h("th.is-num", null, "Cells"))), h("tbody", null, rows))));
        }
        setCsv(cell, ctx, body);
        return h("div.sm-result-body", null, out);
    }

    // Every cell of the embedding, drawn on the GPU, with a lasso that tests
    // every cell (scimapEmbed.js). The selection is the app's, keyed by
    // project and mask label, so the viewer shows the same cells. Its Annotate
    // panel is in the plot sidebar; the step's view switch sits in its bar.
    function umapResult(cell, ctx, body, figs, run) {
        const local = ctx.local(cell.id);
        local.csv = null;
        const color = (cell.params && cell.params.color) || ((run.effective || {}).display || {}).color || body.color || "";
        let embed = null;
        const hooks = {
            instance: () => embed,
            embedding: (host, extras) => {
                embed = window.ScimapEmbed.mount(host, cell.id + ":" + run.run_id, {
                    notebookId: ctx.nb.id, theme: "light", key: (run.effective || {}).label || "X_umap", color,
                    leading: extras.leading, trailing: extras.trailing,
                    onAnnotate: () => {
                        const panel = window.ScimapViews.firstPanel(cell.id);
                        ctx.inspect(cell.id, panel, "annotate");
                    },
                    onColor: (column) => ctx.setColor(cell.id, column),
                    onViewInTissue: () => {
                        if (window.PlexoraCellSelection) window.PlexoraCellSelection.setMode("only");
                        ctx.viewInViewer(cell.id, {});
                    },
                    onOpenInViewer: (handoff) => ctx.openEmbedding(cell.id, handoff),
                    onLabeled: () => ctx.refreshView(),
                    download: (anchor) => window.ScimapViews.download(anchor, window.ScimapViews.step(cell.id),
                        { id: window.ScimapViews.firstPanel(cell.id), view: "embedding", opts: {} }),
                });
            },
        };
        return h("div.sm-result-body", null, window.ScimapViews.grid(cell, ctx, run, figs, hooks));
    }

    // A step's numbers as a sortable table: `{columns: [{key, label, num}], rows}`.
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
        const fmt = (v) => v === null || v === undefined ? "—" : typeof v === "number" ? v.toLocaleString(undefined, { maximumFractionDigits: 4 }) : String(v);
        const head = h("tr", null, table.columns.map((c, i) => h("th.is-sortable" + (c.num ? ".is-num" : ""), {
            "aria-sort": sort && sort.i === i ? (sort.dir > 0 ? "ascending" : "descending") : null,
            onclick: () => { local.plainSort = { i, dir: sort && sort.i === i ? -sort.dir : (c.num ? -1 : 1) }; ctx.rerender(cell.id); },
        }, c.label + (sort && sort.i === i ? (sort.dir > 0 ? " ↑" : " ↓") : ""))));
        const body = h("tbody", null, rows.slice(0, limit).map((r) => h("tr", null,
            r.map((v, i) => h("td" + (table.columns[i] && table.columns[i].num ? ".is-num" : ""), null, fmt(v))))));
        return h("div.sm-stack", null, h("div.sm-plain-scroll", null, h("table.sm-table", null, h("thead", null, head), body)),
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

    function strictWhyNot(ctx) {
        return (ctx.status && ctx.status.needs && ctx.status.needs.strict_rules) || (window.ScimapApi.needs || {}).strict_rules || "";
    }

    async function phenoCall(ctx, rest, body) {
        const API = window.ScimapApi;
        const path = "/api/notebooks/" + encodeURIComponent(ctx.nb.id) + "/celltypes/" + rest;
        const response = await fetch(API.url(path), body === undefined ? {} : { method: "POST",
            headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
        let answer = null;
        try { answer = await response.json(); } catch (err) { answer = null; }
        if (!response.ok || !answer || answer.success === false) {
            throw new Error((answer && (answer.message || (answer.error && answer.error.message))) || "SCIMAP Pro could not read the rules.");
        }
        return answer;
    }

    const ROLES = [
        { key: "pos", title: "Has", hint: "Must be positive" },
        { key: "any", title: "Any of", hint: "At least one positive" },
        { key: "neg", title: "Lacks", hint: "Must be negative (a brighter neighbour's spill is discounted)" },
        { key: "may", title: "May also have", hint: "Allowed; never required, never held against the cell" },
    ];

    function strictRow(r) {
        return { parent: r.parent || "all", name: r.name || "", pos: (r.pos || []).slice(),
            any: (r.any || []).map((g) => (Array.isArray(g) ? g.slice() : [g])), neg: (r.neg || []).slice(),
            may: (r.may || []).slice(), ifm: (r.ifm || []).slice() };
    }

    function strictEditor(cell, ctx, values) {
        const U = window.ScimapUi;
        const local = ctx.local(cell.id);
        const markers = ((ctx.work && ctx.work.markers) || []).filter((m) => !NUCLEAR.test(m));
        const gated = new Set(cell.gated || []);
        const rules = (values.rules || []).map(strictRow);
        const states = (values.states || []).map((s) => ({ name: s.name || "", pos: (s.pos || []).slice(),
            neg: (s.neg || []).slice(), on: (s.on || []).slice() }));
        const params = () => ({ rules: rules.map((r) => ({ ...r })), states: states.map((s) => ({ ...s })),
            engine: "strict", tissue: values.tissue || null });
        const recheck = () => {
            clearTimeout(local.checkTimer);
            local.checkTimer = setTimeout(async () => {
                try { local.check = await phenoCall(ctx, "check", { params: params() }); }
                catch (err) { local.check = { ok: false, problems: [{ row: null, severity: "error", message: err.message }] }; }
                local.version = (local.version || 0) + 1;
                ctx.rerender(cell.id, true);
            }, 500);
        };
        const save = (soon) => {
            values.rules = rules; values.states = states;
            ctx.setParams(cell.id, { rules: params().rules, states: params().states, engine: "strict" }, soon);
            recheck();
        };
        const repaint = () => { save(true); ctx.rerender(cell.id, true); };
        const replace = (found) => {
            rules.splice(0, rules.length, ...(found.rules || []).map(strictRow));
            states.splice(0, states.length, ...(found.states || []));
            local.text = null;
            repaint();
        };
        const busy = (what, fn) => async () => {
            local.busy = what; local.error = null; ctx.rerender(cell.id, true);
            try { await fn(); } catch (err) { local.error = err.message; }
            local.busy = null; local.version = (local.version || 0) + 1; ctx.rerender(cell.id, true);
        };
        const word = (rule, m) => m + ((rule.ifm || []).includes(m) ? "?" : "");
        const shown = (rule, key) => key === "any" ? (rule.any[0] || []) : rule[key];
        const pickField = (rule, role, list, gatedOnly) => {
            const f = U.field({ label: role.title, onOpen: (anchor) => U.pickList(anchor, {
                title: role.title + " · " + role.hint, noun: "markers", multiple: true, allowEmpty: true,
                value: shown(rule, role.key).slice(),
                items: list.map((m) => ({ value: m, label: m + (gatedOnly && !gated.has(m) ? " · no gate" : "") })),
                onChange: (v) => {
                    if (role.key === "any") rule.any = v.length ? [v.slice()].concat(rule.any.slice(1)) : rule.any.slice(1);
                    else rule[role.key] = v.slice();
                    repaint();
                } }) });
            const now = shown(rule, role.key);
            const kb = rule.pos && !rule.pos.length && !rule.any.length && !rule.neg.length;
            f.set(now.length ? now.map((m) => word(rule, m)).join(role.key === "any" ? " or " : ", ")
                : (kb && role.key === "pos" ? "Knowledge base" : "None"), now.length > 1 ? now.length : null);
            if (kb && role.key === "pos") f.node.classList.add("is-kb");
            else if (!now.length) f.node.classList.add("is-empty");
            return f.node;
        };
        const check = local.check || null;
        const problemsAt = (i) => ((check && check.problems) || []).filter((p) => p.row === i);
        const uncallable = new Set(((check && check.types) || []).filter((t) => !t.callable).map((t) => t.row));
        const rows = rules.map((rule, i) => {
            const parents = ["all"].concat(rules.slice(0, i).map((r) => r.name).filter(Boolean));
            const parentField = U.field({ label: "Inside", onOpen: (anchor) => U.pickList(anchor, {
                title: "Inside", noun: "cell types", value: rule.parent,
                items: parents.map((p) => ({ value: p, label: p === "all" ? "All cells" : p })),
                onChange: (v) => { rule.parent = v; repaint(); } }) });
            parentField.set(rule.parent === "all" ? "All cells" : rule.parent);
            const name = h("input.sm-ui-text-input", { type: "text", value: rule.name, placeholder: "Cell type",
                "aria-label": "Cell type name", spellcheck: "false", autocomplete: "off" });
            name.addEventListener("change", () => { rule.name = name.value.trim(); repaint(); });
            const named = rule.pos.concat(...rule.any, rule.neg);
            const missing = named.concat(rule.may).filter((m) => !gated.has(m));
            const found = problemsAt(i);
            const worst = found.some((p) => p.severity === "error") ? "error" : found.length ? "warning" : null;
            const measured = named.length ? iconButton("eye", "Only where measured" + (rule.ifm.length ? ": " + rule.ifm.join(", ") : ""), (ev) => {
                U.pickList(ev.currentTarget, { title: "Only where measured · skipped where the marker has no value",
                    noun: "markers", multiple: true, allowEmpty: true, value: rule.ifm.slice(),
                    items: named.map((m) => ({ value: m, label: m })),
                    onChange: (v) => { rule.ifm = v.slice(); repaint(); } });
            }) : null;
            if (measured && rule.ifm.length) measured.classList.add("is-on");
            return h("div.sm-rule-row.is-strict" + (worst ? ".is-" + worst : "") + (uncallable.has(i) ? ".is-off" : ""), { role: "row" },
                h("span.sm-rule-cell", { role: "cell", "data-label": "Inside" }, parentField.node),
                h("span.sm-rule-cell", { role: "cell", "data-label": "Cell type" }, h("label.sm-ui-text", null, name)),
                ...ROLES.map((role) => h("span.sm-rule-cell", { role: "cell", "data-label": role.title }, pickField(rule, role, markers, true))),
                h("span.sm-rule-cell.sm-rule-tools", { role: "cell" },
                    worst ? h("span.sm-rule-warn.is-" + worst, { "data-tooltip": found.map((p) => p.message).join(" ") }, icon("warning", "xs"))
                        : uncallable.has(i) ? h("span.sm-rule-warn", { "data-tooltip": "A marker it needs is not on this panel: its cells stay at the type above." }, icon("warning", "xs"))
                            : missing.length ? h("span.sm-rule-warn", { "data-tooltip": "No gate yet for " + missing.join(", ") + ". Set it in Gating." }, icon("warning", "xs")) : null,
                    measured,
                    iconButton("x", "Remove this row", () => { rules.splice(i, 1); repaint(); })));
        });
        const head = h("div.sm-rule-row.is-strict.is-head", { role: "row" },
            h("span", { role: "columnheader" }, "Inside"), h("span", { role: "columnheader" }, "Cell type"),
            ...ROLES.map((r) => h("span", { role: "columnheader", "data-tooltip": r.hint }, r.title)), h("span"));
        const typeNames = rules.map((r) => r.name).filter(Boolean);
        const stateRows = states.map((st, i) => {
            const name = h("input.sm-ui-text-input", { type: "text", value: st.name, placeholder: "State",
                "aria-label": "State name", spellcheck: "false", autocomplete: "off" });
            name.addEventListener("change", () => { st.name = name.value.trim(); repaint(); });
            const field = (key, title) => {
                const f = U.field({ label: title, onOpen: (anchor) => U.pickList(anchor, {
                    title, noun: key === "on" ? "cell types" : "markers", multiple: true, allowEmpty: true, value: st[key].slice(),
                    items: (key === "on" ? typeNames : markers).map((m) => ({ value: m, label: m })),
                    onChange: (v) => { st[key] = v.slice(); repaint(); } }) });
                f.set(st[key].length ? st[key].join(", ") : (key === "on" ? "Any type" : "None"), st[key].length > 1 ? st[key].length : null);
                if (!st[key].length) f.node.classList.add("is-empty");
                return f.node;
            };
            return h("div.sm-rule-row.is-state", { role: "row" },
                h("span.sm-rule-cell", { role: "cell", "data-label": "State" }, h("label.sm-ui-text", null, name)),
                h("span.sm-rule-cell", { role: "cell", "data-label": "Has" }, field("pos", "Has")),
                h("span.sm-rule-cell", { role: "cell", "data-label": "Lacks" }, field("neg", "Lacks")),
                h("span.sm-rule-cell", { role: "cell", "data-label": "On" }, field("on", "On")),
                h("span.sm-rule-cell.sm-rule-tools", { role: "cell" },
                    // Like a cell type's row: Run refuses a marker without a gate, so say it here first.
                    (() => { const missing = st.pos.concat(st.neg).filter((m) => !gated.has(m));
                        return missing.length ? h("span.sm-rule-warn", { "data-tooltip": "No gate yet for " + missing.join(", ") + ". Set it in Gating." }, icon("warning", "xs")) : null; })(),
                    iconButton("x", "Remove this state", () => { states.splice(i, 1); repaint(); })));
        });
        const stateHead = h("div.sm-rule-row.is-state.is-head", { role: "row" },
            h("span", { role: "columnheader" }, "State"), h("span", { role: "columnheader" }, "Has"),
            h("span", { role: "columnheader" }, "Lacks"), h("span", { role: "columnheader" }, "On"), h("span"));
        const fileInput = h("input", { type: "file", accept: ".txt,.csv,text/plain,text/csv", hidden: true });
        fileInput.addEventListener("change", busy("import", async () => {
            const file = fileInput.files && fileInput.files[0];
            if (file) replace(await phenoCall(ctx, "read", { text: await file.text() }));
        }));
        const actions = h("div.sm-rules-actions", null,
            button("Add a cell type", { icon: "plus", onclick: () => { rules.push(strictRow({})); repaint(); } }),
            button("Add a state", { kind: "quiet", icon: "plus", onclick: () => { states.push({ name: "", pos: [], neg: [], on: [] }); repaint(); } }),
            rules.length ? null : button("Suggest from my markers", { kind: "quiet", icon: "tag",
                onclick: busy("suggest", async () => replace(await phenoCall(ctx, "suggest"))) }),
            button("Import", { kind: "quiet", icon: "upload", onclick: () => fileInput.click() }),
            button("Library", { kind: "quiet", icon: "book", onclick: busy("library", async () => {
                local.library = (await phenoCall(ctx, "library")).saved || []; local.libraryOpen = !local.libraryOpen; }) }),
            rules.length ? button(local.text != null ? "Table" : "Text", { kind: "quiet", icon: local.text != null ? "table" : "file",
                onclick: local.text != null ? () => { local.text = null; ctx.rerender(cell.id, true); }
                    : busy("text", async () => { local.text = (await phenoCall(ctx, "text", { params: params() })).text; }) }) : null,
            fileInput,
            local.busy ? h("span.sm-rules-note", null, "Working…") : null);
        let library = null;
        if (local.libraryOpen) {
            const nameInput = h("input.sm-ui-text-input", { type: "text", placeholder: "Name", "aria-label": "Save as", spellcheck: "false" });
            library = h("div.sm-rules-library", null,
                (local.library || []).length ? h("div.sm-rules-saved", null, ...(local.library || []).map((x) =>
                    h("button.sm-rules-saved-item", { type: "button", onclick: busy("load", async () => replace(await phenoCall(ctx, "read", { name: x.name }))) },
                        x.name, h("span.sm-rules-note", null, " · " + x.types + " types"))))
                    : h("span.sm-rules-note", null, "Nothing saved yet."),
                rules.length ? h("div.sm-rules-save", null, nameInput, button("Save", { kind: "quiet", icon: "save",
                    onclick: busy("save", async () => {
                        local.library = (await phenoCall(ctx, "library", { params: params(), name: nameInput.value.trim() })).saved || [];
                    }) })) : null);
        }
        let textView = null;
        if (local.text != null) {
            const area = h("textarea.sm-rules-text", { spellcheck: "false", "aria-label": "Rules as text", rows: 12 });
            area.value = local.text;
            textView = h("div.sm-rules-textview", null, area, h("div.sm-rules-actions", null,
                button("Apply", { icon: "check", onclick: busy("apply", async () => replace(await phenoCall(ctx, "read", { text: area.value }))) }),
                button("Copy", { kind: "quiet", icon: "copy", onclick: () => navigator.clipboard && navigator.clipboard.writeText(area.value) })));
        }
        const summary = [];
        if (check && check.mode) summary.push(check.mode === "hybrid" ? "Knowledge base with your edits" : "Your rules only");
        const errors = ((check && check.problems) || []).filter((p) => p.severity === "error");
        const general = (check && check.problems) || [];
        if (rules.length && local.check === undefined) recheck();
        return h("div.sm-rules", null,
            h("p.sm-rules-intro", null, "Each row is a cell type. A row with markers is held strictly; a suggested row with none is the knowledge base's. ",
                "A row inside another must also meet that one."),
            gated.size ? null : h("p.sm-rules-warn", null, icon("warning", "xs"), " No gates are set yet. Set them in Gating, then come back."),
            summary.length || errors.length ? h("p.sm-rules-status" + (errors.length ? ".is-error" : ""), null,
                errors.length ? (errors.length + (errors.length === 1 ? " problem" : " problems") + " to fix before running") : summary.join(" · ")) : null,
            general.length ? h("ul.sm-rules-problems", null, ...general.map((p) => h("li.is-" + p.severity, null, p.message))) : null,
            local.error ? h("p.sm-rules-warn", null, icon("warning", "xs"), " " + local.error) : null,
            textView || (rules.length ? h("div.sm-rule-table", { role: "table", "aria-label": "Cell types" }, head, rows) : null),
            !textView && states.length ? h("div.sm-rule-table", { role: "table", "aria-label": "States" }, stateHead, stateRows) : null,
            actions, library);
    }

    // Cell types from gates: one row per cell type, read top to bottom.
    function rulesEditor(cell, ctx, values) {
        // Strict rules: the Cell Type Builder's step (scimapBuilder.js); the table stays as its fallback.
        if (values.engine === "strict" && !strictWhyNot(ctx)) {
            return window.ScimapBuilder ? window.ScimapBuilder.step(cell, ctx, values) : strictEditor(cell, ctx, values);
        }
        const U = window.ScimapUi;
        const markers = ((ctx.work && ctx.work.markers) || []).filter((m) => !NUCLEAR.test(m));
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
        const colorOf = ctx.colorOf(body.column);
        const local = ctx.local(cell.id);
        const sort = local.sort || { key: "count", dir: -1 };
        const items = body.categories.map((c, i) => ({ id: c, i, count: body.pooled_counts[i], pct: body.pooled_pcts[i] }));
        items.sort((a, b) => sort.key === "id" ? a.id.localeCompare(b.id, undefined, { numeric: true }) * sort.dir : (a[sort.key] - b[sort.key]) * sort.dir);
        const th = (label, k, isNum) => h("th.is-sortable" + (isNum ? ".is-num" : ""), {
            onclick: () => { local.sort = { key: k, dir: sort.key === k ? -sort.dir : (k === "id" ? 1 : -1) }; ctx.rerender(cell.id); },
            "aria-sort": sort.key === k ? (sort.dir > 0 ? "ascending" : "descending") : null,
        }, label + (sort.key === k ? (sort.dir > 0 ? " ↑" : " ↓") : ""));
        return h("div.sm-stack", { style: { maxWidth: "520px" } },
            h("div.sm-stack-head", null, h("span.sm-section-label", null, "All cells"),
                h("span.sm-section-note", null, body.images.length > 1 ? "pooled over images; cells as the unit, descriptive" : "")),
            h("table.sm-table", null,
                h("thead", null, h("tr", null, th("Group", "id"), th("Cells", "count", true), th("%", "pct", true))),
                h("tbody", null, items.map((it) => h("tr", null,
                    h("td", null, h("span.sm-swatch-id", { style: { fontSize: "12px" } },
                        h("span.sm-swatch", { style: { background: colorOf(it.id, it.i) } }), it.id)),
                    h("td.is-num", null, n(it.count)), h("td.is-num.is-muted", null, pct(it.pct)))))));
    }

    // The numbers behind a step, as CSV.
    function setCsv(cell, ctx, body) {
        const local = ctx.local(cell.id);
        local.csv = null;
        if (cell.tool === "composition" && body.images) {
            local.csv = () => P().csv("composition.csv", ["image"].concat(body.categories),
                body.images.map((img, i) => [img].concat(body.pcts[i])));
        } else if (cell.tool === "distance" && body.matrices) {
            local.csv = () => P().csv("spatial_distance.csv", ["image", "from", "to", "distance"],
                body.images.flatMap((img) => body.categories.flatMap((a, i) => body.categories.map((b, j) => [img, a, b, body.matrices[img][i][j]]))));
        } else if (cell.tool === "interaction" && body.matrices) {
            const at = (img, key, i, j) => ((body.matrices[img][key] || [])[i] || [])[j] ?? null;
            local.csv = () => P().csv("interaction.csv", ["image", "cell", "neighbor", "log_ratio", "observed", "expected", "score", "p_adjusted"],
                body.images.flatMap((img) => body.categories.flatMap((a, i) => body.categories.map((b, j) =>
                    [img, a, b, at(img, "log_ratio", i, j), at(img, "observed", i, j), at(img, "expected", i, j),
                     at(img, "score", i, j), at(img, "p", i, j)]))));
        } else if (body.composition && body.groups) {
            local.csv = () => P().csv("neighborhoods.csv", ["neighborhood"].concat(body.composition.kinds),
                body.groups.map((g, i) => [g.id].concat(body.composition.fractions[i])));
        }
    }

    // The step's footer, one row in every step: View in tissue on the left,
    // the suggested next steps on the right.
    // On a narrow page the actions keep their icons and the suggestions fold
    // into "Next" (CSS container query on .sm-cell-foot).
    function resultFoot(cell, ctx, run) {
        const viewable = canView(cell, ctx);
        const act = (label, iconName, onclick, disabled, why) => {
            const b = button(label, { icon: iconName, onclick });
            b.classList.add("sm-foot-act");
            b.setAttribute("aria-label", label);
            b.title = disabled ? why : label;
            if (disabled) b.disabled = true;
            return b;
        };
        // Export, CSV and Figure Builder are the plot's, in the sidebar.
        // The image the tissue plots show is the one the viewer opens.
        const actions = [act("View in tissue", "image", () => ctx.viewInViewer(cell.id, imageBody()), !viewable.ok, viewable.why)];
        return h("div.sm-cell-foot", null, h("div.sm-foot-actions", null, actions), nextPart(cell, ctx));
    }

    function nextIds(cell, ctx) {
        // Counts data has its own order (Normalize first); the server sends it.
        // A guided analysis leads with its own "Next: Step 5" (scimapWorkflow.js).
        if (ctx.guidedActive && ctx.guidedActive()) return [];
        const own = (ctx.view.next || {})[cell.tool];
        return (own || NEXT[cell.tool] || []).filter((id) => {
            const a = ctx.view.availability[id];
            // In a guided analysis a tool that opens later is not suggested yet.
            if (ctx.locked && ctx.locked(id)) return false;
            return a && a.enabled && !ctx.nb.cells.some((c) => c.tool === id && c.created_at > cell.created_at);
        });
    }

    function nextPart(cell, ctx) {
        const ids = nextIds(cell, ctx);
        if (!ids.length) return null;
        const fold = h("button.sm-btn.sm-btn-dashed.sm-next-fold", { type: "button", "aria-haspopup": "menu",
            onclick: (e) => ctx.menu(e.currentTarget, ids.map((id) => ({ label: ctx.tools[id].name, icon: ctx.tools[id].icon || "plus",
                onSelect: () => ctx.addTool(id, {}, cell.id) }))) }, "Next ▾");
        return h("div.sm-next", null, h("span.sm-next-label", null, "Suggested next"),
            ids.map((id) => h("button.sm-btn.sm-btn-dashed.sm-next-step", { type: "button", "data-guide": "next:" + id, onclick: () => ctx.addTool(id, {}, cell.id) },
                "+ " + ctx.tools[id].name)), fold);
    }

    function nextRow(cell, ctx) {
        const part = nextPart(cell, ctx);
        return part ? h("div.sm-cell-foot", null, h("span.sm-spacer"), part) : null;
    }

    // -- states ----------------------------------------------------------------

    // A running step: one line, its counts and time when the run reports them
    // (scimapProgress.js).
    function progress(cell, ctx) {
        if (window.ScimapProgress) return window.ScimapProgress.line(cell, ctx);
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
            const shown = Object.assign({}, err, {
                title: err.title || {
                    interrupted: "Plexora was closed while this step ran",
                }[err.code] || window.ScimapError.TITLES[err.code] || "The step did not finish",
            });
            return h("div.sm-failure.has-err", null, window.ScimapError.node(shown, {
                ws: ctx.ws, where: "step", retry: () => ctx.run(cell.id),
                extra: [button(cell.tool === "prepare" ? "Edit the setup" : "Settings", { icon: "cog",
                    onclick: () => openSettings(cell, ctx) })],
                note: shownRun(cell) ? "Nothing was written. The previous result is still shown below." : "Nothing was written.",
            }));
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
                button("Settings", { icon: "cog", onclick: () => openSettings(cell, ctx) }),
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
        return h("div.sm-stale", { role: "status" }, icon("warning"), text,
            button("Keep as is", { onclick: () => ctx.op({ op: "keep", id: cell.id }) }),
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
    /** C8 (PRINCIPLES-21, UX-R2-02): a refusal of this step (a run, Run all,
     *  an edit) stays on it, role alert, until dismissed or the step runs. */
    function stepNotice(cell, ctx) {
        const local = ctx.local(cell.id);
        if (!local.notice || !ctx.ws || !ctx.ws.noticeNode) return null;
        return ctx.ws.noticeNode(local.notice, () => { local.notice = null; ctx.rerender(cell.id); });
    }

    function render(...args) {
        const section = renderStep(...args);
        const [cell, ctx] = args;
        // A guided step ends on the way to the next one, and Skip.
        if (section && ctx.stepFoot && section.classList.contains("is-open") && !section.classList.contains("is-settings")) {
            const foot = ctx.stepFoot(cell);
            if (foot) section.append(foot);
        }
        if (section && window.ScimapPicker) window.ScimapPicker.upgrade(section, { theme: "light" });
        return section;
    }

    function renderStep(cell, ctx) {
        const tool = ctx.tools[cell.tool];
        if (!tool) return h("section.sm-cell", null, h("div.sm-cell-head", null, "Unknown step"));
        const local = ctx.local(cell.id);
        const run = shownRun(cell);
        const busy = cell.state === "running" || cell.state === "queued";
        if (busy) local.settings = false;
        const settings = !!local.settings && !busy;
        const configure = !settings && (cell.state === "idle" || (cell.state === "cancelled" && !run));
        const classes = ["sm-cell"];
        if (configure || settings) classes.push("is-configure");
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
            if (cell.tool === "prepare") section.append(window.ScimapPrepare.manager(cell, ctx));
            else if (cell.tool === NAMES_TOOL) section.append(...mappingBody(cell, ctx));
            else if (cell.tool === "regions") section.append(window.ScimapRegions.form(cell, ctx));
            else if (cell.tool === "subset") section.append(window.ScimapSubset.form(cell, ctx));
            else section.append(...form(cell, ctx, {}).filter(Boolean));
            return section;
        }
        let sub = "";
        const opts = {};
        if (cell.tool === "gate" && !cell.collapsed) sub = "Gates on marker values, shared with the image viewer";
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
        opts.sub = sub;
        const top = head(cell, ctx, opts);
        // The whole head folds and unfolds the step; its own controls keep theirs.
        if (cell.state !== "queued") {
            top.classList.add("is-toggle");
            top.addEventListener("click", (e) => {
                if (e.target.closest("button, a, input, select, textarea, label, [role=menu]")) return;
                if (window.getSelection && String(window.getSelection()).length) return;
                e.stopPropagation();
                ctx.op({ op: "set_collapsed", id: cell.id, collapsed: !cell.collapsed });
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
                ctx.op({ op: "set_collapsed", id: cell.id, collapsed: false });
            });
        }
        if (!open) return section;
        if (local.history && cell.versions && cell.tool !== "prepare") section.append(...window.ScimapHistory.panel(cell, ctx));
        const scope = scopeNote(cell, ctx);
        if (scope) section.append(scope);
        const stopped = interruptedNote(cell, ctx);
        if (stopped) section.append(stopped);
        const both = keptBothNote(cell);
        if (both) section.append(both);
        const imported = importedNote(cell, ctx);
        if (imported) section.append(imported);

        if (cell.state === "running") {
            section.append(progress(cell, ctx));
            return section;
        }
        if (cell.state === "failed") section.append(failure(cell, ctx));
        if (cell.tool === "gate") {
            // Always the gating view: its run is a save, not a result to show.
            section.append(window.ScimapGate.body(cell, ctx));
            return section;
        }
        if (configure) {
            if (cell.tool === "prepare") section.append(window.ScimapPrepare.manager(cell, ctx));
            else if (cell.tool === NAMES_TOOL) section.append(...mappingBody(cell, ctx));
            else if (cell.tool === "regions") section.append(window.ScimapRegions.form(cell, ctx));
            else if (cell.tool === "subset") section.append(window.ScimapSubset.form(cell, ctx));
            else section.append(...form(cell, ctx, {}).filter(Boolean));
            return section;
        }
        if (!run) return section;
        if (cell.state === "outdated" && cell.stale) {
            const banner = staleBanner(cell, ctx);
            if (banner) section.append(banner);
        }
        if (cell.tool === "regions") {
            const pending = window.ScimapRegions.pendingBanner(cell, ctx);
            if (pending) section.append(pending);
        }
        if (cell.tool === "subset") {
            // Its result is data, not a figure: what it kept and the way onto it.
            section.append(window.ScimapSubset.done(cell, ctx));
            return section;
        }
        if (cell.tool === "prepare") {
            section.append(window.ScimapPrepare.done(cell, ctx));
            const next = nextRow(cell, ctx);
            if (next) section.append(next);
            return section;
        }
        // data-guide-state: whether the figures are in yet, the one signal a
        // guide pointing at a plot has that the result is on screen.
        const slot = h("div.sm-result", { "data-guide-state": "pending" });
        // Held at the height it last had while the figures come, so a step
        // that re-renders (a collapse, a poll) does not shrink and regrow.
        if (local.height) slot.style.minHeight = local.height + "px";
        else slot.append(h("div.sm-headline", null, h("p.sm-unit", null, "Drawing the figures…")));
        section.append(slot);
        section.append(resultFoot(cell, ctx, run));
        const next = followups(cell, ctx);
        if (next) section.append(...next);
        Promise.all([ctx.result(cell.id, run.run_id),
            // The views on offer and the panels the step shows; a UMAP's
            // embedding is drawn by the page, so nothing is drawn for it here.
            ctx.figures(cell.id, run.run_id)]).then(([body, figs]) => {
            slot.innerHTML = "";
            const line = headline(cell, body, ctx);
            if (line) slot.append(line);
            const drawn = resultBody(cell, ctx, body, figs, run);
            if (drawn) slot.append(drawn);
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

    return { render, shownRun, NEXT, statePill, canDelete, openSettings, failure, rulesEditor };
})();
