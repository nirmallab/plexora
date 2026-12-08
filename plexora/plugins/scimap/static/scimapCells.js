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

    /** Under this width a cut settings summary says nothing ("Ch…", "4 pr…"): it is hidden, and the
     *  title's tooltip still holds it. A summary that fits whole stays. */
    const SUB_MIN = 80;
    // The result-name chip likewise: "int…" names nothing; its tooltip holds the name.
    const CHIP_MIN = 56;
    const cramp = typeof ResizeObserver === "function" ? new ResizeObserver((entries) => entries.forEach((e) => {
        const el = e.target;
        if (!el.isConnected) { cramp.unobserve(el); return; }
        const chip = el.classList.contains("sm-code-chip");
        el.classList.toggle("is-cramped", subCramped(e.contentRect.width, el.scrollWidth, chip ? CHIP_MIN : SUB_MIN));
        // A cut name says itself in full on hover.
        if (chip) el.toggleAttribute("data-tooltip", el.scrollWidth > el.clientWidth + 1);
        if (chip && el.hasAttribute("data-tooltip")) el.setAttribute("data-tooltip", el.textContent);
    })) : null;

    function subCramped(width, needed, min) {
        return width < (min || SUB_MIN) && needed > Math.ceil(width) + 1;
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
            parts.push(button("Close settings", { class: "sm-btn-sm",
                onclick: () => { local.settings = false; ctx.rerender(cell.id, true); } }));
            parts.push(deleteButton(cell, ctx));
            return h("div.sm-cell-head", null, parts);
        }
        if (label && cell.tool !== "prepare" && cell.tool !== "composition" && cell.tool !== "expression") {
            parts.push(codeChip(label));
        }
        if (cell.tool === "prepare" && ctx.work.exists) parts.push(codeChip(ctx.work.file));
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
        // "Showing v2 (v3 was cancelled)": never cut off like the settings beside it.
        if (opts.showing) parts.push(h("span.sm-cell-showing", null, opts.showing));
        // The settings in short; where the head has no room it gives way, and
        // the title still says it on hover.
        const sub = h("span.sm-cell-sub", { "data-tooltip": opts.sub && opts.sub.length > 30 ? opts.sub : null }, opts.sub || "");
        if (opts.sub && cramp) cramp.observe(sub);
        parts.push(sub);
        if (opts.sub) parts[2].setAttribute("data-tooltip", opts.sub);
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
        // Prepare's head carries the data settings (coordinates, image matching): they set the data it prepared.
        if (cell.tool === "prepare" && ctx.work.exists && cell.state !== "running" && cell.state !== "queued") {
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
            if (offer.applied) {
                // UX-R5-04: done, in the past tense, with the data the next steps use.
                return h("div.sm-followups.is-applied", null, icon("filter"),
                    h("span.sm-banner-text", null, offer.text),
                    h("span.sm-data-chip.is-subset.is-static", { "data-tooltip": "The data the next steps use" },
                        icon("filter", "xs"), h("span", null, offer.name + " · " + n(offer.kept) + " cells")));
            }
            const text = h("span.sm-banner-text", null, "Leave the flagged cells out of the steps that follow?");
            // D: the reasons to leave out; an unticked reason's cells stay (its
            // value joins "keep" in the condition). BIOLOGIST-R5-04: isolated
            // and crowded start unticked ("kept, flagged").
            const kept = new Set();
            const byDefault = new Set(offer.kept_by_default || []);
            // Check quality's rows (body.categories): the cycle kept through (cyclic imaging, SCIMAP Pro's
            // pp.cycleRetention column), whether it applies, and the images left out whole.
            const cyc = { info: null, through: null, on: true, out: new Set(), imageColumn: null, listeners: [] };
            const whereOf = () => {
                if (!offer.column) return offer.count;
                const where = { [offer.column]: ["keep"].concat(Array.from(kept)) };
                if (cyc.imageColumn && cyc.out.size) where[cyc.imageColumn] = { not: Array.from(cyc.out) };
                if (cyc.info && cyc.on) where[cyc.info.column] = { min: cyc.through };
                return where;
            };
            const act = button(offer.label, { class: "sm-btn-sm", onclick: async () => {
                const params = Object.assign({}, offer.params, { where: whereOf() });
                const markers = cycleMarkers(cyc, ctx);
                if (markers) params.markers = markers;
                const id = await ctx.addTool(offer.tool, params, cell.id, { offer: true });
                if (id && offer.run) ctx.run(id);
            } });
            // Ignore: every cell kept and the steps after stop saying so; the flags stay in the data, the
            // leave-out stays here. For this run only (notebooks.flags_ignored).
            const ignore = (on) => ctx.op({ op: "ignore_flags", id: cell.id, ignore: on });
            if (cell.flags_ignored) {
                byDefault.forEach((v) => kept.add(v)); // the leave-out as offered: isolated and crowded stay
                return h("div.sm-followups.is-ignored", null, icon("filter"), h("span", null, "Flags ignored"),
                    h("span.sm-muted", { "aria-hidden": "true" }, "·"),
                    button("Undo", { class: "sm-btn-sm", kind: "quiet", onclick: () => ignore(false) }),
                    h("span.sm-spacer"), act);
            }
            const skip = button("Ignore", { class: "sm-btn-sm", kind: "quiet", onclick: () => ignore(true) });
            skip.setAttribute("data-tooltip", "Keep every cell and stop the reminders. The flags stay in the data.");
            const chips = h("div.sm-followup-reasons", { role: "group", "aria-label": "Reasons to leave out" });
            let reasons = [];
            let sections = false;
            const types = h("div.sm-followup-types", { hidden: true });
            const panel = h("div.sm-cycles-host");
            const recount = () => {
                if (!offer.count || !window.ScimapSubset) return;
                window.ScimapSubset.count(ctx, cell.id, whereOf()).then((a) => {
                    const left = a.of - a.count;
                    const dropped = cyc.info ? droppedMarkers(cyc).length : 0;
                    if (!left && !dropped && !kept.size && !cyc.info) {
                        // A subset of every cell would only copy the data.
                        text.textContent = "No cells were flagged.";
                        act.remove();
                        skip.remove();
                        chips.remove();
                        types.remove();
                        return;
                    }
                    act.disabled = !left && !dropped;
                    if (sections) {
                        // The whole decision in one line: what goes, then one button.
                        const parts = [left ? "Leave out " + n(left) + " of " + n(a.of) + " cells" : "Keep every cell"];
                        if (dropped) parts.push("drop " + dropped + " marker" + (dropped === 1 ? "" : "s"));
                        if (cyc.out.size) parts.push(cyc.out.size + " image" + (cyc.out.size === 1 ? "" : "s") + " whole");
                        text.textContent = parts.join(" · ");
                        act.textContent = left || dropped ? "Apply" : offer.label;
                        return;
                    }
                    const going = reasons.filter((r) => !kept.has(r.value)).map((r) => r.value);
                    text.textContent = left ? leaveOutWords(left, a.of, going) : "Nothing left out: tick a reason.";
                }).catch(() => null);
                retype();
            };
            // "Flagged by cell type": SCIMAP Pro's count per type for the
            // ticked reasons, read again when a reason is ticked or unticked.
            let asked = 0;
            const retype = () => {
                if (!offer.column || !ctx.flaggedByType) return;
                const mine = ++asked;
                ctx.flaggedByType(cell.id, Array.from(kept)).then((report) => {
                    if (mine !== asked) return;
                    types.textContent = "";
                    types.hidden = !(report && report.rows && report.rows.length);
                    if (types.hidden) return;
                    types.append(flaggedByTypeList(report));
                }).catch(() => { types.hidden = true; });
            };
            if (offer.column) {
                ctx.result(cell.id, (cell.run || {}).run_id).then((body) => {
                    reasons = (body && body.reasons) || [];
                    reasons.forEach((r) => { if (byDefault.has(r.value)) kept.add(r.value); });
                    if (body && body.categories) {
                        sections = true;
                        cyc.imageColumn = (body.cycles && body.cycles.image_column) || (ctx.work && ctx.work.image_column) || "imageid";
                        if (body.cycles) {
                            cyc.info = body.cycles;
                            cyc.through = body.cycles.suggest_through;
                        }
                        // Whole images go by the image, not by their cells' reason: the odd ones start ticked.
                        kept.add("odd image");
                        (body.image_review || []).forEach((r) => { if (r.odd) cyc.out.add(r.image); });
                        panel.append(qcSections(body, kept, byDefault, cyc, ctx, recount));
                        recount();
                        return;
                    }
                    if (reasons.length >= 2 || kept.size) {
                        chips.append(h("span.sm-followup-label", null, "Leave out"));
                        reasons.forEach((r) => {
                            const off = byDefault.has(r.value);
                            const note = h("span.sm-followup-kept", null, "kept, flagged");
                            note.hidden = !off;
                            const box = h("input", { type: "checkbox", checked: !off, onchange: () => {
                                if (box.checked) kept.delete(r.value); else kept.add(r.value);
                                note.hidden = box.checked || !byDefault.has(r.value);
                                recount();
                            } });
                            chips.append(h("label.sm-followup-reason" + (off ? ".is-kept" : ""), null, box,
                                h("span", null, r.label), h("span.sm-followup-n", null, n(r.n)), note));
                        });
                    }
                    recount();
                }).catch(() => recount());
            } else {
                recount();
            }
            return h("div.sm-followups", null, icon(offer.tool === "subset" ? "filter" : "plus"), text, act, skip, panel, chips, types);
        });
    }

    /** The markers of the cycles after the one kept through; none when the cycles' markers are not known. */
    function droppedMarkers(cyc) {
        const out = [];
        if (!cyc.on || !cyc.info) return out;
        (cyc.info.cycles || []).forEach((c) => {
            if (c.index > cyc.through && Array.isArray(c.markers)) out.push(...c.markers);
        });
        return out;
    }

    /** The markers a leave-out keeps, or null when it keeps them all. */
    function cycleMarkers(cyc, ctx) {
        const gone = new Set(droppedMarkers(cyc));
        if (!gone.size) return null;
        return ((ctx.work && ctx.work.markers) || []).filter((m) => !gone.has(m));
    }

    /** Check quality's leave-out as rows, one per kind of flag (server: tools.QUALITY_CATEGORIES): a tick, a name,
     *  a count; what it means is the name's tooltip. Whole images and Lost across cycles open for their choices. */
    function qcSections(body, kept, byDefault, cyc, ctx, changed) {
        const rows = [];
        const cats = (body.categories || []).filter((c) => c.key !== "images");
        // Whole images whenever an image could go, Lost across cycles whenever cycles were read.
        if (imageCandidates(body, cyc).length) {
            rows.push(imagesRow(body, cyc, changed));
        }
        if (cyc.info) rows.push(cyclesRow(body, cyc, ctx, changed));
        cats.forEach((cat) => rows.push(reasonRow(cat, kept, byDefault, changed)));
        // Image QC first, as the viewer's own call; then images, cycles, cells, position.
        const order = ["image_qc", "images", "cycles", "cells", "position", "other"];
        rows.sort((a, b) => order.indexOf(a.dataset.category) - order.indexOf(b.dataset.category));
        return h("div.sm-qc-rows", { role: "group", "aria-label": "Flags to leave out, by kind" }, rows);
    }

    /** One row: a tick (or an icon), the name with its meaning as tooltip, what it holds on the right, and an
     *  optional body that a chevron opens. */
    function qcRow(key, title, help, control, meta, body, open) {
        const chevron = body ? iconButton("chevD", "Show " + title, () => {
            const opened = body.hidden;
            body.hidden = !opened;
            chevron.setAttribute("aria-expanded", opened ? "true" : "false");
            row.classList.toggle("is-open", opened);
        }, "sm-qc-chev") : null;
        if (chevron) chevron.setAttribute("aria-expanded", open ? "true" : "false");
        if (body) body.hidden = !open;
        const row = h("div.sm-qc-row" + (open ? ".is-open" : ""), { "data-category": key },
            h("div.sm-qc-line", null, control,
                h("span.sm-qc-title", { "data-tooltip": help || null }, title), meta, chevron),
            body);
        return row;
    }

    function reasonRow(cat, kept, byDefault, changed) {
        const values = (cat.reasons || []).map((r) => r.value);
        const box = h("input", { type: "checkbox", "aria-label": "Leave out " + cat.title });
        const count = h("span.sm-qc-count");
        const subs = [];
        const sync = () => {
            const going = (cat.reasons || []).filter((r) => !kept.has(r.value));
            box.checked = going.length === values.length;
            box.indeterminate = going.length > 0 && going.length < values.length;
            count.textContent = n(going.reduce((s, r) => s + r.n, 0)) + (going.length < values.length ? " of " + n(cat.n) : "");
            row.classList.toggle("is-off", going.length === 0);
            subs.forEach((f) => f());
        };
        box.addEventListener("change", () => {
            values.forEach((v) => { if (box.checked) kept.delete(v); else kept.add(v); });
            sync();
            changed();
        });
        let body = null;
        if (values.length > 1) {
            body = h("div.sm-qc-reasons");
            (cat.reasons || []).forEach((r) => {
                const sub = h("input", { type: "checkbox", onchange: () => {
                    if (sub.checked) kept.delete(r.value); else kept.add(r.value);
                    sync();
                    changed();
                } });
                const label = h("label.sm-followup-reason", null, sub, h("span", null, r.label), h("span.sm-followup-n", null, n(r.n)));
                subs.push(() => { sub.checked = !kept.has(r.value); label.classList.toggle("is-kept", !sub.checked); });
                body.append(label);
            });
        }
        const row = qcRow(cat.key, cat.title, cat.help, box, count, body, false);
        sync();
        return row;
    }

    /** The images worth a decision, worst first: failed as a whole, or under the image share by the last cycle, or
     *  under the keep share at the cycle kept through. Each `{image, why, kept, odd, suggested, n}`. */
    function imageCandidates(body, cyc) {
        const info = cyc.info;
        const byImage = new Map(((info && info.images) || []).map((i) => [i.image, i]));
        const position = info ? Math.max(0, (info.cycles || []).findIndex((c) => c.index === cyc.through)) : 0;
        const lastPos = info ? (info.cycles || []).length - 1 : 0;
        const out = [];
        (body.image_review || []).forEach((r) => {
            const curve = byImage.get(r.image);
            const now = curve && cyc.on ? curve.kept[position] : null;
            const end = curve ? curve.kept[lastPos] : null;
            const suggested = Boolean(r.odd) || (info && (info.suggest_out || []).includes(r.image));
            const low = now !== null && now < info.keep_share;
            if (!r.odd && !suggested && !low) return;
            const why = r.odd ? "unlike the others"
                : end !== null && end < info.image_out ? Math.round(100 * end) + "% by cycle " + info.cycles[lastPos].index
                    : Math.round(100 * now) + "% at cycle " + cyc.through;
            out.push({ image: r.image, why, kept: now, odd: Boolean(r.odd), suggested, n: r.n });
        });
        return out.sort((a, b) => (b.odd - a.odd) || ((a.kept === null ? 1 : a.kept) - (b.kept === null ? 1 : b.kept)));
    }

    /** Whole images: how many go, one button for the suggested ones; opened, the images worth a look and every
     *  image behind Show all, filtered by name -- for 100 images as for 4. */
    function imagesRow(body, cyc, changed) {
        const all = body.image_review || [];
        const meta = h("span.sm-qc-count");
        const action = h("span.sm-qc-action");
        const list = h("div.sm-qc-images");
        let showAll = false;
        let filter = "";
        const tell = () => { cyc.listeners.forEach((f) => f()); changed(); };
        const line = (r, why) => {
            const box = h("input", { type: "checkbox", checked: cyc.out.has(r.image), "aria-label": "Leave " + r.image + " out",
                onchange: () => { if (box.checked) cyc.out.add(r.image); else cyc.out.delete(r.image); tell(); } });
            return h("label.sm-qc-image" + (cyc.out.has(r.image) ? ".is-out" : ""), { title: r.image }, box,
                h("span.sm-qc-image-name", null, r.image), h("span.sm-qc-image-why", null, why || ""));
        };
        const draw = () => {
            const found = imageCandidates(body, cyc);
            const suggested = found.filter((c) => c.suggested);
            const cells = all.filter((r) => cyc.out.has(r.image)).reduce((s, r) => s + (r.n || 0), 0);
            meta.textContent = cyc.out.size ? cyc.out.size + " out · " + n(cells) + " cells" : "none out";
            action.textContent = "";
            const pending = suggested.filter((c) => !cyc.out.has(c.image));
            if (pending.length) {
                action.append(button("Leave out " + pending.length + " suggested", { class: "sm-btn-sm", kind: "quiet",
                    onclick: () => { pending.forEach((c) => cyc.out.add(c.image)); tell(); } }));
            }
            list.textContent = "";
            found.forEach((c) => list.append(line(c, c.why)));
            const toggle = button(showAll ? "Hide" : "All " + all.length + " images", { class: "sm-btn-sm", kind: "quiet",
                onclick: () => { showAll = !showAll; draw(); } });
            list.append(toggle);
            if (showAll) {
                const box = h("div.sm-qc-images-all");
                const input = h("input.sm-input.sm-qc-filter", { type: "search", placeholder: "Filter", value: filter,
                    "aria-label": "Filter images", oninput: () => { filter = input.value; fill(); } });
                const fill = () => {
                    box.textContent = "";
                    const q = filter.trim().toLowerCase();
                    all.filter((r) => !q || r.image.toLowerCase().includes(q)).forEach((r) => box.append(line(r, (r.pct || 0) + "%")));
                };
                fill();
                list.append(input, box);
            }
        };
        cyc.listeners.push(draw);
        draw();
        return qcRow("images", "Whole images", "Images unlike the others, or mostly lost across cycles. Left out whole.",
            h("span.sm-qc-icon", { "aria-hidden": "true" }, icon("image", "xs")), h("span.sm-qc-meta", null, action, meta), list, true);
    }

    /** Lost across cycles: a tick, the cycle kept through and the cells it costs; opened, the options, a slider and
     *  the plot of nuclei kept by cycle. */
    function cyclesRow(body, cyc, ctx, changed) {
        const info = cyc.info;
        const count = h("span.sm-qc-count");
        const lost = () => (info.images || []).filter((i) => !cyc.out.has(i.image)).reduce((s, i) => {
            const p = Math.max(0, info.cycles.findIndex((c) => c.index === cyc.through));
            return s + Math.round((i.n || 0) * (1 - i.kept[p]));
        }, 0);
        const sync = () => {
            count.textContent = cyc.on ? "through cycle " + cyc.through + " · " + n(lost()) + " cells" : "off";
            row.classList.toggle("is-off", !cyc.on);
        };
        const box = h("input", { type: "checkbox", checked: cyc.on, "aria-label": "Leave out cells lost across cycles",
            onchange: () => { cyc.on = box.checked; cyc.listeners.forEach((f) => f()); changed(); } });
        const detail = cyclePanel(cyc, ctx, changed);
        const row = qcRow("cycles", "Lost across cycles",
            "Cells whose nucleus is gone by a later cycle: every marker imaged after reads glass.", box, count, detail, true);
        cyc.listeners.push(sync);
        sync();
        return row;
    }

    /** The options, the slider and one plot of the share of cells keeping their nucleus by cycle. The plot keeps
     *  its size for 2 cycles or 100 and 4 images or 100: up to 3 cycles a dot per image on each later cycle, from 4
     *  a line per image (past 12 images the median, the band of 80% of them and the images worth a look). */
    function cyclePanel(cyc, ctx, changed) {
        const info = cyc.info;
        const cycles = info.cycles || [];
        const images = info.images || [];
        const last = cycles.length - 1;
        const at = () => Math.max(0, cycles.findIndex((c) => c.index === cyc.through));
        const total = ((ctx.work && ctx.work.markers) || []).length;
        const known = cycles.every((c) => Array.isArray(c.markers));
        const markersKept = (position) => total - cycles.slice(position + 1)
            .reduce((s, c) => s + (Array.isArray(c.markers) ? c.markers.length : 0), 0);
        const NS = "http://www.w3.org/2000/svg";
        const el = (tag, attrs, text) => {
            const node = document.createElementNS(NS, tag);
            Object.entries(attrs || {}).forEach(([k, v]) => node.setAttribute(k, v));
            if (text !== undefined) node.textContent = text;
            return node;
        };
        const strip = cycles.length <= 3;
        const W = 560, L = 40, R = 12, T = 8;
        const H = strip ? 24 + 30 * last : 132, B = strip ? 20 : 24;
        const svg = el("svg", { class: "sm-cycles-chart", viewBox: "0 0 " + W + " " + H, role: "img",
            "aria-label": "Share of each image's cells keeping their nucleus, by cycle" });
        const card = { node: h("div.sm-cycles-card", { hidden: true, role: "dialog", "aria-label": "Image" }),
            image: null, pinned: null, timer: 0 };
        const plot = h("div.sm-cycles-plot", null, svg, card.node);
        const quantile = (sorted, q) => {
            if (!sorted.length) return 1;
            const p = (sorted.length - 1) * q;
            const lo = Math.floor(p), hi = Math.ceil(p);
            return sorted[lo] + (sorted[hi] - sorted[lo]) * (p - lo);
        };
        const worth = () => new Set(imageCandidates({ image_review: images.map((i) => ({ image: i.image })) }, cyc).map((c) => c.image));

        function showCard(img, event) {
            clearTimeout(card.timer);
            card.image = img.image;
            const out = cyc.out.has(img.image);
            card.node.textContent = "";
            card.node.append(h("strong.sm-cycles-card-name", { title: img.image }, img.image),
                h("span.sm-cycles-card-said", null, Math.round(100 * img.kept[at()]) + "% at cycle " + cyc.through
                    + " · " + Math.round(100 * img.kept[last]) + "% by " + cycles[last].index),
                button(out ? "Keep image" : "Leave image out", { class: "sm-btn-sm", onclick: (e) => {
                    e.stopPropagation();
                    if (cyc.out.has(img.image)) cyc.out.delete(img.image); else cyc.out.add(img.image);
                    cyc.listeners.forEach((f) => f());
                    changed();
                    showCard(img, null);
                } }));
            card.node.hidden = false;
            if (event) {
                const box = plot.getBoundingClientRect();
                card.node.style.left = Math.min(Math.max(0, event.clientX - box.left + 12), Math.max(0, box.width - 220)) + "px";
                card.node.style.top = Math.max(0, event.clientY - box.top - 64) + "px";
            }
            draw();
        }
        function hideCard(now) {
            clearTimeout(card.timer);
            const go = () => { if (card.pinned) return; card.node.hidden = true; card.image = null; draw(); };
            if (now) go(); else card.timer = setTimeout(go, 250);
        }
        card.node.addEventListener("pointerenter", () => clearTimeout(card.timer));
        card.node.addEventListener("pointerleave", () => { if (!card.pinned) hideCard(); });
        const unpin = (e) => {
            if (!plot.isConnected && card.node.dataset.drawn) { document.removeEventListener("pointerdown", unpin); return; }
            if (card.pinned && !plot.contains(e.target)) { card.pinned = null; hideCard(true); }
        };
        document.addEventListener("pointerdown", unpin);
        // A mark that names an image: hover shows its card, a click pins it.
        const hover = (mark, img) => {
            mark.addEventListener("pointerdown", (e) => e.stopPropagation());
            mark.addEventListener("pointerenter", (e) => { if (!card.pinned) showCard(img, e); });
            mark.addEventListener("pointerleave", () => { if (!card.pinned) hideCard(); });
            mark.addEventListener("click", (e) => {
                card.pinned = card.pinned === img.image ? null : img.image;
                if (card.pinned) showCard(img, e); else hideCard(true);
            });
        };
        const markClass = (img, flagged) => (cyc.out.has(img.image) ? " is-out" : flagged.has(img.image) ? " is-low" : "")
            + (card.image === img.image ? " is-hover" : "");

        function drawStrip(flagged) {
            // Up to 3 cycles: a row per later cycle, a dot per image at its share kept through it.
            const x = (v) => L + v * (W - L - R);
            [0, 0.5, 1].forEach((v) => {
                svg.append(el("line", { x1: x(v), x2: x(v), y1: T, y2: H - B, class: "sm-cycles-grid" }));
                svg.append(el("text", { x: x(v), y: H - 6, class: "sm-cycles-axis", "text-anchor": "middle" }, Math.round(100 * v) + "%"));
            });
            svg.append(el("line", { x1: x(info.keep_share), x2: x(info.keep_share), y1: T, y2: H - B, class: "sm-cycles-share" }));
            cycles.slice(1).forEach((c, k) => {
                const position = k + 1;
                const cy = T + 15 + 30 * k;
                const chosen = cyc.on && position === at();
                svg.append(el("text", { x: L - 6, y: cy + 3, class: "sm-cycles-axis" + (c.failed ? " is-failed" : "")
                    + (chosen ? " is-chosen" : ""), "text-anchor": "end" }, "C" + c.index));
                images.forEach((img, j) => {
                    const jitter = images.length > 1 ? ((j * 7919) % 11 - 5) * 1.2 : 0;
                    const dot = el("circle", { cx: x(img.kept[position]), cy: cy + jitter, r: images.length > 40 ? 2.5 : 3.5,
                        class: "sm-cycles-dot" + markClass(img, flagged) });
                    hover(dot, img);
                    svg.append(dot);
                });
            });
        }

        function drawLines(flagged) {
            const x = (i) => L + (last ? i / last : 0.5) * (W - L - R);
            const y = (v) => T + (1 - v) * (H - T - B);
            const tickEvery = cycles.length <= 12 ? 1 : cycles.length <= 30 ? 5 : 10;
            [0, 0.5, 1].forEach((v) => {
                svg.append(el("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), class: "sm-cycles-grid" }));
                svg.append(el("text", { x: L - 6, y: y(v) + 3, class: "sm-cycles-axis", "text-anchor": "end" }, Math.round(100 * v) + "%"));
            });
            svg.append(el("line", { x1: L, x2: W - R, y1: y(info.keep_share), y2: y(info.keep_share), class: "sm-cycles-share" }));
            cycles.forEach((c, i) => {
                if (i === 0 || i === last || (c.index % tickEvery === 0)) {
                    svg.append(el("text", { x: x(i), y: H - 6, class: "sm-cycles-axis" + (c.failed ? " is-failed" : ""), "text-anchor": "middle" }, String(c.index)));
                }
                if (c.failed) {
                    const mark = el("circle", { cx: x(i), cy: H - B + 4, r: 3, class: "sm-cycles-failed" });
                    mark.append(el("title", null, "Cycle " + c.index + " (" + c.stain + ") looks failed"));
                    svg.append(mark);
                }
            });
            const inside = images.filter((img) => !cyc.out.has(img.image));
            let lines = images;
            if (images.length > 12) {
                const lo = [], mid = [], hi = [];
                cycles.forEach((c, i) => {
                    const v = inside.map((img) => img.kept[i]).sort((a, b) => a - b);
                    lo.push(quantile(v, 0.1)); mid.push(quantile(v, 0.5)); hi.push(quantile(v, 0.9));
                });
                const band = hi.map((v, i) => x(i).toFixed(1) + "," + y(v).toFixed(1))
                    .concat(lo.map((v, i) => x(i).toFixed(1) + "," + y(v).toFixed(1)).reverse()).join(" ");
                svg.append(el("polygon", { points: band, class: "sm-cycles-band" }));
                svg.append(el("polyline", { points: mid.map((v, i) => x(i).toFixed(1) + "," + y(v).toFixed(1)).join(" "), class: "sm-cycles-median" }));
                lines = images.filter((img) => flagged.has(img.image) || cyc.out.has(img.image))
                    .sort((a, b) => a.kept[last] - b.kept[last]).slice(0, 10);
            }
            const hits = [];
            lines.forEach((img) => {
                const points = img.kept.map((v, i) => x(i).toFixed(1) + "," + y(v).toFixed(1)).join(" ");
                svg.append(el("polyline", { points, class: "sm-cycles-line" + markClass(img, flagged) }));
                const hit = el("polyline", { points, class: "sm-cycles-hit" });
                hover(hit, img);
                hits.push(hit);
            });
            hits.forEach((hit) => svg.append(hit));
            if (cyc.on) svg.append(el("line", { x1: x(at()), x2: x(at()), y1: T - 4, y2: H - B + 4, class: "sm-cycles-rule" }));
            return { x };
        }

        let geometry = null;
        const draw = () => {
            svg.textContent = "";
            const flagged = worth();
            geometry = strip ? null : drawLines(flagged);
            if (strip) drawStrip(flagged);
        };
        if (!strip) {
            // Pointing at the line chart picks the nearest cycle.
            const pickAt = (event) => {
                const box = svg.getBoundingClientRect();
                const sx = (event.clientX - box.left) * (W / box.width);
                const i = Math.max(0, Math.min(last, Math.round(((sx - L) / (W - L - R)) * last)));
                setThrough(cycles[i].index, true);
            };
            let dragging = false;
            svg.addEventListener("pointerdown", (e) => { dragging = true; svg.setPointerCapture(e.pointerId); pickAt(e); });
            svg.addEventListener("pointermove", (e) => { if (dragging) pickAt(e); });
            svg.addEventListener("pointerup", () => { dragging = false; });
        }

        // The cycle kept through: a slider and its words, or two buttons for two cycles.
        const said = h("span.sm-cycles-said");
        let slider = null;
        const sliderHost = h("div.sm-cycles-slider");
        if (typeof window.PlexoraSlider === "function") {
            slider = new window.PlexoraSlider(sliderHost, { min: 1, max: cycles.length, step: 1, value: at() + 1,
                ariaLabel: "Keep markers through cycle", onInput: (v) => setThrough(cycles[Number(v) - 1].index, false),
                onChange: (v) => setThrough(cycles[Number(v) - 1].index, false) });
        } else {
            const range = h("input", { type: "range", min: 1, max: cycles.length, step: 1, value: at() + 1,
                "aria-label": "Keep markers through cycle", oninput: () => setThrough(cycles[Number(range.value) - 1].index, false) });
            sliderHost.append(range);
        }

        // The options (SCIMAP Pro's pp.cycleRetention), each one click.
        const KINDS = { best: "Most data", even: "Even loss", all: "Every marker" };
        const optionButtons = [];
        const options = (info.options || []).length ? h("div.sm-cycles-options", { role: "group", "aria-label": "Options" },
            (info.options || []).map((o) => {
                const tip = "Cycle " + o.through + " · " + o.markers + " of " + o.of_markers + " markers · " + n(o.cells) + " cells"
                    + (o.out.length ? " · leaves out " + o.out.join(", ") : "");
                const b = button(KINDS[o.kind] + " · C" + o.through + " · " + Math.round(100 * o.data) + "%", { class: "sm-btn-sm sm-cycles-option",
                    kind: "quiet", onclick: () => {
                        (info.options || []).forEach((p) => p.out.forEach((i) => cyc.out.delete(i)));
                        o.out.forEach((i) => cyc.out.add(i));
                        cyc.on = true;
                        if (slider) slider.set(Math.max(0, cycles.findIndex((c) => c.index === o.through)) + 1, { silent: true });
                        setThrough(o.through, false);
                    } });
                b.setAttribute("data-tooltip", tip);
                b._option = o;
                optionButtons.push(b);
                return b;
            })) : null;

        function setThrough(index, fromChart) {
            cyc.through = index;
            const p = at();
            said.textContent = "C" + cycles[p].index + (known ? " · " + markersKept(p) + "/" + total + " markers" : "");
            if (fromChart && slider) slider.set(p + 1, { silent: true });
            optionButtons.forEach((b) => b.classList.toggle("is-active", b._option.through === index
                && b._option.out.every((i) => cyc.out.has(i))));
            cyc.listeners.forEach((f) => f());
            changed();
        }
        cyc.listeners.push(draw);
        card.node.dataset.drawn = "1";
        const panel = h("div.sm-cycles", null, options,
            h("div.sm-cycles-pick", null, h("span.sm-cycles-pick-label", null, "Through"), sliderHost, said),
            plot, (info.warnings || []).map((t) => h("p.sm-cycles-warn", { role: "note" }, t)));
        const tell = changed;
        changed = () => {};
        setThrough(cyc.through, false);
        changed = tell;
        return panel;
    }


    /** UX-R5-04: the leave-out bar is a proposal until it is applied
     *  (notebooks.leave_out_words says the same on the server). `reasons`:
     *  the flags it leaves out, "Leave out 631 edge-flagged cells?". */
    function leaveOutWords(left, of, reasons) {
        // Lowered for the sentence, an acronym kept ("image QC", not "image qc").
        const words = (reasons || []).map((r) => String(r).trim().split(" ")
            .map((w) => (/^[A-Z]{2,}$/.test(w) ? w : w.toLowerCase())).join(" ")).filter(Boolean);
        const said = !words.length ? "flagged" : words.length === 1 ? words[0] + "-flagged"
            : words.slice(0, -1).map((w) => w + "-").join(", ") + " or " + words[words.length - 1] + "-flagged";
        return "Leave out " + n(left) + " " + said + " cells? " + n(of - left) + " would stay. Nothing is deleted.";
    }

    /** "named clusters" -> "Named clusters"; a column a person named stays as written. */
    function capFirst(text) {
        const s = String(text || "");
        return /^[a-z]+( |$)/.test(s) ? s.charAt(0).toUpperCase() + s.slice(1) : s;
    }

    /** BIOLOGIST-R5-04: the share of each cell type the leave-out removes, as
     *  bars, with the warning when one type loses far more than the rest. */
    function flaggedByTypeList(report) {
        const rows = report.rows || [];
        const top = Math.max(1, ...rows.map((r) => r.pct || 0));
        const list = h("div.sm-flag-types-rows", { role: "list" }, rows.map((r) => h("div.sm-flag-type", { role: "listitem" },
            h("span.sm-flag-type-name", { title: r.type }, r.type),
            h("span.sm-flag-type-bar", { "aria-hidden": "true" },
                h("span", { style: "width:" + Math.max(0, Math.min(100, 100 * (r.pct || 0) / top)).toFixed(1) + "%" })),
            h("span.sm-flag-type-pct", null, (r.pct || 0) + "%"))));
        return h("div.sm-flag-types", null,
            // Data with no cell labels is read per image (server: notebooks._types_column).
            h("div.sm-flag-types-head", null, h("span", null, report.by === "image" ? "Flagged by image" : "Flagged by cell type"),
                h("span.sm-flag-types-of", { title: report.column }, (report.by === "image" ? "" : capFirst(report.column_title || report.column) + " · ") + (report.overall || 0) + "% of all cells")),
            list,
            report.warn ? h("p.sm-flag-types-warn", { role: "note" }, report.warn) : null);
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
        if (cell.state !== "running" && cell.state !== "queued" && cell.tool !== "gate") {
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
        ctx.menu(anchor, items);
    }

    // -- fields ----------------------------------------------------------------

    // A field shown only for one choice of another ("Resolution" for Leiden)
    // reads that other field's value, or its default when it was never set.
    // `show_if_area`: shown only while that other field reads ROIs, neighborhoods or aggregates (the server's
    // `cell.areas`), as Marker expression's comparison is.
    function visible(field, values, fields, cell) {
        // Clustering's and UMAP's Use: only once a Batch correction ran on this data (or a choice is kept).
        if (field.kind === "representation" && !(((cell && cell.choices) || {})[field.name] || []).length
            && !values[field.name]) return false;
        if (field.show_if_area) {
            const k = field.show_if_area;
            const column = values[k] || ((cell && cell.choice_defaults) || {})[k];
            if (!column || !((cell && cell.areas) || []).includes(column)) return false;
        }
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
            if (field.kind === "segmented" || field.kind === "column" || field.kind === "representation") refresh();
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
            const input = h("input.sm-input.is-number", { type: "number", "aria-label": field.label,
                value: String(value ?? ""), min: field.min ?? null, max: field.max ?? null, step: field.step ?? 1,
                placeholder: field.placeholder || null, style: { width: field.kind === "seed" ? "72px" : "80px" } });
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
                : (field.optional ? ((cell.confirm && cell.confirm[field.name]) || "") : fallback);
            const items = (field.optional ? [{ value: "", label: field.placeholder || "Automatic" }] : [])
                .concat(bad ? [{ value: bad.value, label: bad.value + " (gone)" }] : [])
                .concat(choices.map((c) => ({ value: c, label: (cell.from_file || []).includes(c) ? c + " · from the file" : c })));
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
            return categoryControl(field, cell, ctx, values, set);
        case "toggle": {
            const sw = window.ScimapUi.toggle({ on: Boolean(value), label: field.label, onChange: (on) => set(on, true) });
            return sw.node;
        }
        case "text": {
            const input = h("input.sm-input", { type: "text", "aria-label": field.label, value: value || "",
                placeholder: field.placeholder || "", style: { width: "200px" }, spellcheck: "false" });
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

    /** A distance field's unit: the coordinates' recorded unit, never the field's static "px"
     *  (BEGINNER-R5-02). Micrometres need no conversion; pixels say what they are in µm when the
     *  pixel size is known, and a µm per-image scale (images in different units) is µm too. */
    function unitText(field, ctx, value) {
        if (field.unit !== "px") return field.unit;
        const work = ctx.work || {};
        if ((work.coordinate_unit || work.coordinates) === "um" || (work.spatial_scale || {}).unit === "um") return "µm";
        const sizes = Object.values(work.pixel_size || {}).filter(Boolean);
        if (sizes.length && sizes.every((s) => s === sizes[0]) && value) {
            return "px · " + (value * sizes[0]).toFixed(1) + " µm at " + window.ScimapFormat.pixel(sizes[0]);
        }
        return "px";
    }

    // The nuclear stains a step leaves out by default: the server's list (whole names, imaging only), so a
    // gene such as DNAAF1 is never one (BEGINNER-R5-07).
    const stainsOf = (ctx) => new Set(((ctx && ctx.work) || {}).stains || []);

    /** The values a `category` / `categories` field offers: the labels of the column another field of the
     *  form reads (`of`, its value or the column it defaults to), or the markers (`of: "@markers"`,
     *  nuclear stains left out). */
    function categoryItems(field, cell, ctx, values) {
        const work = ctx.work || {};
        if (field.of === "@markers") {
            const stains = stainsOf(ctx);
            return (work.markers || []).map(String).filter((m) => !stains.has(m));
        }
        const choices = (cell.choices || {})[field.of] || [];
        const column = values[field.of] || (cell.choice_defaults || {})[field.of] || choices[choices.length - 1];
        const info = (work.columns || []).find((c) => c.name === column);
        return ((info && info.categories) || []).map(String);
    }

    /** One label of a column (Hotspots' cell type), or several (Proximity score's cell types). */
    function categoryControl(field, cell, ctx, values, set) {
        const items = categoryItems(field, cell, ctx, values);
        const value = values[field.name];
        if (!items.length) return h("span.sm-form-help", null, field.empty || "Nothing to choose yet");
        if (field.kind === "category") {
            const list = (field.optional ? [{ value: "", label: field.placeholder || "Automatic" }] : [])
                .concat(items.map((c) => ({ value: c, label: c })));
            const current = value && items.includes(value) ? value : (field.optional ? "" : items[0]);
            return pickField(field.label, list, current, (v) => set(v || null, true));
        }
        const picked = () => (Array.isArray(values[field.name]) ? values[field.name] : []).map(String)
            .filter((v) => items.includes(v));
        const said = (list) => list.length ? list.join(", ") : "None chosen";
        const summary = h("span.sm-form-value", null, said(picked()));
        let changed = false;
        const choose = button("Choose", { class: "sm-btn-sm",
            onclick: (e) => window.ScimapUi.pickList(e.currentTarget, {
                title: field.label, noun: field.noun || "choices", multiple: true, items, value: picked(),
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
                title: field.label, noun: "channels", multiple: true, items: all, value: chosen,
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
            : all.filter((m) => !stains.has(m));
        const left = all.length - chosen.length;
        const said = (k) => k + " of " + all.length + " selected";
        const summary = h("span.sm-form-value", null, said(chosen.length));
        const out = all.filter((m) => !chosen.includes(m));
        // What is left out, after Choose; nothing when every marker is in ("11 of 11 selected" says it).
        const words = values[field.name] && values[field.name].length ? (out.length && out.length <= 3 ? out.join(", ") + " left out" : "chosen by hand")
            : (left ? (out.length <= 3 ? out.join(", ") + " left out" : "nuclear and background channels left out") : "");
        const note = words ? h("span.sm-form-help", null, words) : null;
        // The notebook's one list picker: it applies as it changes, and the
        // step is drawn again once it closes.
        let changed = false;
        const choose = button("Choose", { class: "sm-btn-sm",
            onclick: (e) => ctx.chooseMarkers(e.currentTarget, all, chosen, (picked) => {
                changed = true;
                set(picked.length === all.filter((m) => !stains.has(m)).length &&
                    picked.every((m) => !stains.has(m)) ? null : picked, true);
                summary.textContent = said(picked.length);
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

    function fieldRow(f, cell, ctx, values, refresh) {
        const id = "sm-help-" + cell.id + "-" + f.name;
        const auto = cell.auto && cell.auto[f.name] && (values[f.name] === undefined || values[f.name] === null || values[f.name] === "")
            ? h("span.sm-form-help.sm-auto-note", { "data-auto": f.name }, cell.auto[f.name]) : null;
        // What the value means in this data (a radius in cells), else the field's own help (PR-6). One line beside
        // the control (owner, 2026-12-06): its first sentence, the whole of it on hover.
        const said = (cell.field_notes && cell.field_notes[f.name]) || f.help;
        const help = said ? helpLine(id, said) : null;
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
            const common = tool.fields.filter((f) => !f.group && !["mapping", "groups", "rules"].includes(f.kind) && visible(f, values, tool.fields, cell));
            const advanced = tool.fields.filter((f) => f.group === "advanced" && visible(f, values, tool.fields, cell));
            const out = [];
            if (cell.confirm) out.push(confirmStrip(cell, ctx));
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
                const said = set.map((f) => f.label + ": " + faceValue(f, values[f.name])).join(" · ");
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
            // Compare groups waits for its pre-filled choices to be confirmed (RC-5).
            const text = said || (cell.confirm ? "Confirm the comparison first" : null)
                || ((cell.invalid || []).length ? "Choose another column first" : null);
            const hint = row.querySelector(".sm-hint");
            run.disabled = !!text;
            if (hint) {
                hint.textContent = text || (opts && opts.hint) || costText(cell);
                hint.classList.toggle("is-bad", !!text);
            }
        };
        const adv = window.ScimapAdvanced ? window.ScimapAdvanced.box(cell, ctx, blocked) : null;
        if (window.ScimapAdvanced) setTimeout(() => blocked(window.ScimapAdvanced.blockedText(cell, ctx)), 0);
        else if (cell.confirm || (cell.invalid || []).length) blocked(null);
        // Owner, 2026-12-06: More settings, Advanced and Reset defaults on one line, the reset a quiet text action
        // at its right; each opened body full width below.
        const reset = h("button.sm-folds-reset", { type: "button", "data-tooltip": "Every setting back to its default",
            onclick: () => ctx.op({ op: "reset_params", id: cell.id }) }, "Reset defaults");
        return [wrap, h("div.sm-folds", null, moreSlot, adv, reset), row];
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
     *  steps done and, until the step is done, the step after it (the Next block under a finished step says the
     *  rest). Right: why the run cannot start (`hint`), the quiet actions, Skip step (guided, not yet resolved)
     *  and the primary. `o.next === false` / `o.skip === false` leave those out. */
    function stepBar(cell, ctx, o) {
        const opts = o || {};
        const info = ctx.stepInfo ? ctx.stepInfo(cell) : null;
        let where = null;
        if (info) {
            const share = Math.max(0, Math.min(1, (info.done || 0) / Math.max(1, info.of || 1)));
            where = h("div.sm-stepbar-where", null,
                h("span.sm-stepbar-step", null, "Step " + info.index + " of " + info.total),
                info.next && opts.next !== false ? h("span.sm-stepbar-next", { "data-tooltip": "The step after this one" },
                    "Next: " + info.next) : null,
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
        const bar = stepBar(cell, ctx, { primary: save, quiet: [local.nameActs], hint: source ? "" : "Choose the groups to name first" });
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
        // Clustering's suggested names (tl.nameClusters) live in the name field itself: the suggestion is its muted
        // placeholder, a check at its right (or Enter, Tab) fills it in, and its dropdown lists the top candidates
        // with their confidence above the notebook's labels. Nothing is filled without a click or a key.
        const N = U.names;
        const data = cell.data_id || "main";
        const nameOf = N && N.has(source, data) ? N.of(source, data) : null;
        const conf = (c) => (c === null || c === undefined ? null : Number(c).toFixed(2));
        const suggested = (rec) => {
            if (!rec || !rec.name) return [];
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
        const rows = shown.map((g, i) => {
            const markers = (summary.top_markers || [])[groups.indexOf(g)] || [];
            const row = h("div.sm-annot-row", { role: "row" });
            const rec = nameOf ? nameOf(g.id) : null;
            const combo = U.combo({ value: names[g.id] || "", placeholder: "Enter a name", label: "Name for " + g.id,
                accept: rec && rec.name ? { value: rec.name, label: "Use the suggestion" } : null,
                suggest: () => {
                    const top = suggested(rec);
                    return top.concat(knownLabels(ctx, names).filter((v) => !top.some((t) => t.value === v)));
                },
                onInput: (v) => { names[g.id] = v; statusOf(row, g); paintProgress(); paintAccept(); },
                onCommit: () => ctx.setParams(cell.id, { names: Object.assign({}, names) }),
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
                    (summary.top_notes || [])[groups.indexOf(g)]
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
            h("span.sm-annot-markers", { role: "columnheader" }, icon("bars", "xs"), "Top markers",
                h("span.sm-ui-info", { tabindex: "0", "data-tooltip": "Markers at least 1.5 times higher in the group than in the other groups" }, icon("info", "xs"))),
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
        const sure = nameOf ? groups.filter((g) => { const r = nameOf(g.id); return r && ACCEPTED.includes(r.tier) && r.name; }) : [];
        const acceptAll = sure.length ? button("Accept suggestions", { icon: "check", onclick: () => {
            sure.forEach((g) => { if (!String(names[g.id] || "").trim()) names[g.id] = nameOf(g.id).name; });
            // Each field takes its name as its typed value, in place: no redraw that could draw it from older settings.
            shown.forEach((g, i) => { combos[i].set(names[g.id] || ""); statusOf(rows[i][0], g); });
            paintProgress();
            paintAccept();
            ctx.setParams(cell.id, { names: Object.assign({}, names) }, true);
        } }) : null;
        const paintAccept = () => {
            if (!acceptAll) return;
            const open = sure.filter((g) => !String(names[g.id] || "").trim()).length;
            acceptAll.disabled = !open;
            acceptAll.setAttribute("data-tooltip", open ? (open === 1 ? "Fills 1 empty group with its suggested name"
                : "Fills " + open + " empty groups with their suggested names") + "; uncertain ones (?, Unknown) stay empty"
                : "Every suggestion is in");
        };
        paintAccept();
        const more = groups.length > limit ? h("button.sm-btn-link.sm-annot-more", { type: "button",
            onclick: () => { local.showAll = true; ctx.rerender(cell.id); } }, "Show all " + groups.length + " groups") : null;
        const out = h("div.sm-annot-table" + (nameOf ? ".has-offers" : ""), { role: "table", "aria-label": "Group names" }, head, rows.flat(), more,
            // With suggestions the bar ends on the "inferred" label at the right; the note takes its own line.
            h("div.sm-annot-foot" + (nameOf ? ".has-offers" : ""), null, nameOf ? N.inferred("is-foot") : null,
                h("span.sm-annot-note", null, icon("info", "xs"), "The same name on several groups joins them. Writes a new column; ",
                    h("span.sm-mono", null, source), " stays as it is.")));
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
            const unit = (body.unit && body.unit.text) || "";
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
            if (note.kind === "follows" || note.kind === "fitted") alerts.push(h("p.sm-result-note.is-warn", null, icon("warning", "xs"), h("span", null, note.text)));
            else more.push(h("p.sm-result-note", null, note.text));
        });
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
        if (!top.length && !alerts.length && !more.length) return null;
        const local = ctx.local(cell.id);
        const fold = more.length ? h("details.sm-result-more", { open: local.moreOpen ? true : null,
            ontoggle: (e) => { local.moreOpen = e.currentTarget.open; } },
        h("summary", null, icon("chevR", "xs"), h("span", null, foldTitle(offers.length, more.length - (offers.length ? 1 : 0)))),
        h("div.sm-result-more-body", null, more)) : null;
        return h("div.sm-headline", null, top, alerts.length ? h("div.sm-result-alerts", null, alerts) : null, fold);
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
    function checkThese(cell, ctx, lines) {
        return h("div.sm-check-these", null, h("span.sm-check-title", null, "Check these"),
            h("ul", null, lines.map((line) => h("li", null, computedPill(), h("span", null, line.text),
                line.marker ? h("button.sm-btn-link.sm-check-gate", { type: "button",
                    onclick: () => openGate(cell, ctx, line.marker) }, "Open the " + line.marker + " gate") : null))));
    }

    /** The notebook's gate step on `marker`; with none yet, a gate step is added on it, on this step's data. */
    async function openGate(cell, ctx, marker) {
        const nb = ctx.notebook ? ctx.notebook() : ctx.nb;
        const gate = ((nb && nb.cells) || []).find((c) => c.tool === "gate");
        if (!gate) {
            const answer = await ctx.op({ op: "add_cell", tool: "gate", params: { marker }, after: cell.id,
                                          data_id: cell.data_id || "main" });
            const id = answer && answer.created && answer.created[0];
            if (id) ctx.goStep(id);
            return;
        }
        const local = ctx.local(gate.id);
        if (local.gate) {
            local.gate.p.marker = marker;
            local.gate.p.quadrant = null;
        }
        ctx.setParams(gate.id, { marker, quadrant: null }, true);
        ctx.goStep(gate.id);
        if (ctx.rerender) ctx.rerender(gate.id);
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
                    // The neighborhoods table takes each neighborhood's call from the check: draw it again.
                    if (cell.tool === "neighborhoods" && ctx.refreshResult) ctx.refreshResult(cell.id);
                }).catch((e) => {
                    go.disabled = false;
                    go.textContent = "Check stability";
                    row.append(h("span.sm-stability-err", null, " " + ((e && e.message) || "The check failed.")));
                });
            } });
            row.append(go, h("span.sm-stability-hint", null, cell.tool === "neighborhoods"
                ? "Regroups the neighborhoods with other seeds and against shuffled neighbor mixes, on a sample. Nothing is written."
                : "Reclusters with other seeds and against shuffled markers, on a sample. About a minute; nothing is written."));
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
            hooks.markers = (opts, key) => window.ScimapMarkers.render({ body, opts, key, colorOf, nameOf });
            hooks.markersCsv = (opts) => window.ScimapMarkers.csv(body, opts);
        }
        if (tool === "composition") hooks.table = () => compositionTable(cell, ctx, body);
        else if (body.table) hooks.table = () => plainTable(cell, ctx, body.table);
        const out = [window.ScimapViews.grid(cell, ctx, run, figs, hooks)];
        if (tool === "neighborhoods" && body.niches && (body.niches.rows || []).length) out.push(nicheTable(cell, ctx, body.niches));
        if (tool === "cluster" && (body.names || []).length) out.push(namesTable(cell, ctx, body));
        if (body.mapping && body.groups) out.push(mappingTable(cell, ctx, body));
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

    // Neighborhood detection, each neighborhood across images (server: results._niches / niche_calls). The
    // image is the unit: per-image ratios, "k of n images", a p only from six images. No composite score:
    // stability, presence and the defining types sit side by side; a verdict word only where they agree.
    const NICHE_STABLE = {
        held: ["Holds together", "A reseeded run keeps most of its cells together, and they are not closer to another neighborhood."],
        loose: ["Not re-found", "A reseeded run does not keep its cells together: it may come from the grouping rather than the tissue."],
        between: ["Sits between", "Many of its cells are closer to another neighborhood than to their own."],
        partly: ["Partly", "A reseeded run keeps some of its cells together: neither clearly re-found nor lost."],
    };

    function foldText(x) {
        if (x == null) return "";
        return (x >= 10 ? x.toFixed(0) : x.toFixed(1)) + "×";
    }

    function pText(p) {
        return p < 0.001 ? "<0.001" : String(Number(p.toPrecision(2)));
    }

    function nicheType(t, niches) {
        const unit = niches.word || "image";
        const tip = [t.kind + ": " + foldText(t.fold) + " its share of the " + unit
            + (t.pooled ? " (all cells pooled: no " + unit + " has enough of this neighborhood)" : " (median over " + t.n + " " + unit + "s; log2 ratio " + (t.log2 != null ? t.log2.toFixed(2) : "–") + ")")
            + (t.share != null ? "; " + pct(t.share * 100) + " of the neighborhood" : "") + "."];
        if (!t.pooled) tip.push("More " + t.kind + " than in the " + unit + " as a whole in " + t.k + " of " + t.n + " " + unit + "s.");
        if (t.p_adj != null) tip.push("Adjusted p " + t.p_adj + " (raw " + t.p + "): signed-rank test of the per-" + unit + " ratios, corrected over every neighborhood and cell type tested.");
        return h("span.sm-niche-type", { "data-tooltip": tip.join(" ") },
            h("strong", null, t.kind), " " + foldText(t.fold),
            t.pooled ? null : h("span.sm-niche-k", null, " · " + t.k + "/" + t.n),
            t.p_adj != null ? h("span.sm-niche-k", null, " · p " + pText(t.p_adj)) : null);
    }

    /** The neighborhoods one holds nearly the same mix as, short: "domain_1" -> "1", more than two as a count. */
    function nearWords(ids) {
        if (ids.length > 2) return ids.length + " others";
        const cut = (id) => String(id).replace(/^.*_(?=[^_]+$)/, "");
        return ids.map(cut).join(" and ");
    }

    function nicheTable(cell, ctx, niches) {
        const unit = niches.word || "image";
        const rows = niches.rows.map((r) => {
            const st = r.stability && NICHE_STABLE[r.stability];
            const verdict = r.verdict ? h("span.sm-niche-verdict" + (r.verdict === "Holds up" ? ".is-ok" : ".is-warn"), {
                "data-tooltip": r.verdict === "Holds up"
                    ? "Stable when regrouped, present in most " + unit + "s" + (niches.testable ? ", and its top cell type comes back " + unit + " after " + unit + "." : ".")
                    : (r.few_images ? "Present in few " + unit + "s." : "Not stable when regrouped.") + " Check it on the tissue before naming it.",
            }, r.verdict) : null;
            return h("tr", null,
                h("td", null, r.id),
                h("td", null, r.name, (r.near || []).length ? h("span.sm-niche-near", {
                    "data-tooltip": "Nearly the same mix as " + r.near.join(", ") + ": likely one compartment." }, " ≈ " + nearWords(r.near)) : null),
                h("td.is-num", null, n(r.cells)),
                h("td", null, h("div.sm-niche-types", null, (r.types || []).map((t) => nicheType(t, niches)))),
                h("td.is-num" + (r.few_images ? ".sm-niche-few" : ""), {
                    "data-tooltip": "Present (at least " + Math.round((niches.presence || 0.01) * 100) + "% of the " + unit + "'s cells) in "
                        + r.present + " of " + r.n_images + " " + unit + "s; at least " + niches.min_cells + " of its cells in " + r.counted + "." },
                    r.present + " of " + r.n_images),
                h("td" + (st ? "" : ".is-muted"), st ? { "data-tooltip": st[1] } : null, st ? st[0] : (niches.ran ? "–" : "Not checked")),
                h("td", null, verdict));
        });
        const table = h("table.sm-table.sm-niche-table", null,
            h("thead", null, h("tr", null, h("th", null, "Neighborhood"), h("th", null, "Suggested name"), h("th.is-num", null, "Cells"),
                h("th", { "data-tooltip": "The cell types that set it apart: each one's share in the neighborhood over its share of the " + unit + ", and in how many " + unit + "s it is higher." }, "Defined by"),
                h("th.is-num", null, "In " + unit + "s"), h("th", null, "Stable"), h("th", null, ""))),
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
            h("span.sm-section-label", null, "Each neighborhood across " + unit + "s"),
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
        let embed = null;
        const hooks = {
            instance: () => embed,
            embedding: (host, extras) => {
                embed = window.ScimapEmbed.mount(host, cell.id + ":" + run.run_id, {
                    notebookId: ctx.nb.id, cell: cell.id, theme: "light", key: (run.effective || {}).label || "X_umap", color,
                    leading: extras.leading, trailing: extras.trailing, cmap: extras.cmap, onCmap: extras.onCmap,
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
                    // The download draws the colour map the plot shows.
                    download: (anchor) => window.ScimapViews.download(anchor, window.ScimapViews.step(cell.id),
                        { id: window.ScimapViews.firstPanel(cell.id), view: "embedding",
                          opts: embed ? { cmap: embed.cmapName() } : {} }),
                });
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
                h("td.is-num.is-muted", null, r.images && r.images.of ? r.images.agree + " of " + r.images.of : "—"));
        };
        const table = (records) => h("table.sm-table", null,
            h("thead", null, h("tr", null, h("th", null, "Cluster"), h("th", null, "Suggestion"), h("th", null, "Markers"),
                h("th.is-num", null, "Cells"), h("th.is-num", { "data-tooltip": "Images where the cluster is found" }, "Images"))),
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
        return h("div.sm-stack.sm-names-table" + (parts.length > 1 ? ".is-split" : ""), null,
            h("div.sm-stack-head", null, h("span.sm-section-label", null, "Suggested names"), N.inferred()),
            h("div.sm-names-cols", null, parts.map(table)), more);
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
            h("div.sm-names-cols", null, parts.map(table)), more);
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
        const fmt = (v) => v === null || v === undefined ? "—" : typeof v === "number" ? v.toLocaleString(undefined, { maximumFractionDigits: 4 }) : String(v);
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
            r.map((v, i) => h("td" + (table.columns[i] && table.columns[i].num ? ".is-num" : ""), null, fmt(v),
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
        const colorOf = ctx.colorOf(body.column);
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
        const pooledNote = body.split ? "pooled over every " + (body.split_noun || "group") + " and image; cells as the unit, descriptive"
            : body.images.length > 1 ? "pooled over images; cells as the unit, descriptive" : "";
        const shares = h("div.sm-stack", { style: { maxWidth: "520px" } },
            h("div.sm-stack-head", null, h("span.sm-section-label", null, "All cells"),
                h("span.sm-section-note", null, pooledNote)),
            h("table.sm-table", null,
                h("thead", null, h("tr", null, th("Group", "id"), th("Cells", "count", true), th("%", "pct", true))),
                h("tbody", null, items.map((it) => h("tr", null,
                    h("td", null, h("span.sm-swatch-id", { style: { fontSize: "12px" } },
                        h("span.sm-swatch", { style: { background: colorOf(it.id, it.i) } }), it.id, nameTag(nameOf(it.id)))),
                    h("td.is-num", null, n(it.count)), h("td.is-num.is-muted", null, pct(it.pct)))))),
            named ? inferredNote() : null);
        // Split by ROIs, neighborhoods or aggregates: SCIMAP Pro's enrichment table under the shares.
        const enrichment = body.enrichment && body.enrichment.table;
        if (!enrichment) return shares;
        return h("div.sm-stack", null, shares,
            h("div.sm-stack-head", null, h("span.sm-section-label", null, "Against the rest of each image")),
            plainTable(cell, ctx, enrichment));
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

    // The "Suggested next" row: the server's list for this step (graph.yaml's
    // `next` edges, then SCIMAP Pro's recipe order on counts data), each
    // `{tool, why}`. A guided analysis leads with its own "Next: Step 5"
    // (scimapWorkflow.js).
    function nextSteps(cell, ctx) {
        if (ctx.guidedActive && ctx.guidedActive()) return [];
        return ((ctx.view.next_by_cell || {})[cell.id] || []).filter(({ tool: id }) => {
            const a = ctx.view.availability[id];
            // In a guided analysis a tool that opens later is not suggested yet.
            if (ctx.locked && ctx.locked(id)) return false;
            return a && a.enabled && ctx.tools[id] && !ctx.nb.cells.some((c) => c.tool === id && c.created_at > cell.created_at);
        });
    }

    function nextPart(cell, ctx) {
        const steps = nextSteps(cell, ctx);
        if (!steps.length) return null;
        const fold = h("button.sm-btn.sm-btn-dashed.sm-next-fold", { type: "button", "aria-haspopup": "menu",
            // A suggestion may carry the new step's settings (ROIs: Cell composition split by them).
            onclick: (e) => ctx.menu(e.currentTarget, steps.map(({ tool: id, why, params }) => ({ label: ctx.tools[id].name, icon: ctx.tools[id].icon || "plus",
                title: why || null, onSelect: () => ctx.addTool(id, params || {}, cell.id) }))) }, "Next ▾");
        return h("div.sm-next", null, h("span.sm-next-label", null, "Suggested next"),
            steps.map(({ tool: id, why, params }) => h("button.sm-btn.sm-btn-dashed.sm-next-step", { type: "button", "data-guide": "next:" + id,
                title: why || ctx.tools[id].name, onclick: () => ctx.addTool(id, params || {}, cell.id) },
                "+ " + ctx.tools[id].name)), fold);
    }

    /** What comes after a step, drawn under it and outside its card: the
     *  guided Next block, or (Custom) the suggested next steps. Shown on a
     *  folded step too: folding Prepare once hid the way on. */
    function after(cell, ctx, foot) {
        let part = foot || null;
        const busy = cell.state === "running" || cell.state === "queued";
        // Custom's suggestions under an open step only: a column of folded
        // steps each with its own "Next" was clutter.
        if (!part && !busy && !cell.collapsed && cell.state !== "failed" && shownRun(cell)) part = nextPart(cell, ctx);
        return part ? h("div.sm-cell-after", { "data-after": cell.id }, part) : null;
    }

    // -- states ----------------------------------------------------------------

    // A running step: one line, its counts and time when the run reports them
    // (scimapProgress.js).
    function progress(cell, ctx) {
        // Stop is the footer's (runningBar).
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
            const shown = Object.assign({}, err, {
                title: err.title || {
                    interrupted: "Plexora was closed while this step ran",
                }[err.code] || window.ScimapError.TITLES[err.code] || "The step did not finish",
            });
            // Retry, Settings and "Nothing was written" are the step's footer's (`failedBar`) when it holds Retry;
            // the block keeps the refusal and its own way forward, never a second primary.
            const inBar = retryInBar(cell, ctx);
            return h("div.sm-failure.has-err", null, window.ScimapError.node(shown, {
                // A study-size refusal: running again changes nothing, so its way forward leads.
                ws: ctx.ws, where: "step", retry: err.code === "too_few_samples" || inBar ? null : () => ctx.run(cell.id),
                quietAction: inBar,
                extra: inBar ? [] : [failSettings(cell, ctx)],
                note: inBar ? null : failNote(cell),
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
                cell.tool === "gate" ? null : button("Settings", { icon: "cog", onclick: () => openSettings(cell, ctx) }),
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
    /** C8 (PRINCIPLES-21, UX-R2-02): a refusal of this step (a run, Run all,
     *  an edit) stays on it, role alert, until dismissed or the step runs. */
    function stepNotice(cell, ctx) {
        const local = ctx.local(cell.id);
        if (!local.notice || !ctx.ws || !ctx.ws.noticeNode) return null;
        const dismiss = () => { local.notice = null; ctx.rerender(cell.id); };
        // POWER-USER-R5-06: a comparison refused for too few samples offers another grouping beside the
        // descriptive route its action adds.
        const more = local.notice.code === "too_few_samples"
            ? [button("Change the grouping", { icon: "cog", class: "sm-btn-sm", onclick: () => { dismiss(); openSettings(cell, ctx); } })] : [];
        return ctx.ws.noticeNode(local.notice, dismiss, more);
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
            section.append(progress(cell, ctx), runningBar(cell, ctx));
            return section;
        }
        if (cell.state === "failed") {
            section.append(failure(cell, ctx));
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
        else slot.append(h("div.sm-headline", null, h("p.sm-unit", null, "Drawing the figures…")));
        section.append(slot);
        const next = followups(cell, ctx);
        if (next) section.append(...next);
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

    return { render, shownRun, nextSteps, nextPart, statePill, canDelete, deleteButton, openSettings, failure, rulesEditor, leaveOutWords, scopeWords,
        nameTable, followups, stepBar, runButton, opensButton, viewTissueButton, actionLabel };
})();
