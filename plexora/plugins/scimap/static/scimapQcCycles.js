// SCIMAP notebook: the QC review's Lost across cycles page parts (ScimapQcFinding draws the page around them).
//
// One decision, three settings that combine freely (owner, 2026-12-18): the cycles to retain (markers imaged later
// are dropped), the images to exclude, and whether the cells lost before the last retained cycle go
// (`decisions.cycles = {choice, through, out, lost}`; server: qcledger.py, page: ScimapQcModel, kept in parity).
// The decision sits on top, as on every finding; the evidence under it: each image's cells still present by cycle,
// the cut-off a knob to drag (the distribution's, scimapQcFinding.js), the markers of each cycle under the axis,
// and every image by name, kept or dropped. The counts are the ledger's: the numbers Apply uses.
//
// ScimapQcCycles.decision(api, f, { next, label }) -> { node, update() }
// ScimapQcCycles.evidence(api, f) -> { node, update(), destroy() }
// ScimapQcCycles.EXPLAIN: the page's first paragraph.
window.ScimapQcCycles = (function () {
    "use strict";

    const { h, icon, n } = window.ScimapDom;
    const M = () => window.ScimapQcModel;
    const NS = "http://www.w3.org/2000/svg";

    const EXPLAIN = "In multiplexed imaging, cells can be lost across imaging cycles. This QC step helps you balance "
        + "the number of cells, markers, and samples retained in your dataset by adjusting which cycles and samples to include.";
    /** Past this many images the names stop at three lines (dropped first), with Show all and a search. */
    const CLAMP = 30;
    /** Past this many images the chart draws the median and the middle 80%, and the lowest images as lines. */
    const LINES = 12;

    function el(tag, attrs, text) {
        const node = document.createElementNS(NS, tag);
        Object.entries(attrs || {}).forEach(([k, v]) => { if (v !== null && v !== undefined) node.setAttribute(k, v); });
        if (text !== undefined) node.textContent = text;
        return node;
    }
    const pct = (v) => Math.round(100 * v) + "%";
    function plural(k, word, many) { return n(k) + " " + (k === 1 ? word : many || word + "s"); }

    /** The panel the run kept (per image, the share of cells still present at each cycle; each cycle's markers). */
    function infoOf(ledger) { return (ledger.cycles && ledger.cycles.panel) || null; }

    /** The setting the page shows: the decision's, else where the review starts (every cycle the run read, no
     *  image out, the lost cells removed). `keepsAll`: nothing leaves. */
    function settingOf(api) {
        const S = api.S, ledger = S.ledger, info = infoOf(ledger) || {};
        const cycles = info.cycles || [];
        const last = cycles.length ? cycles[cycles.length - 1].index : Number((ledger.cycles || {}).start_through || 0);
        const through = M().throughOf(ledger, S.decisions);
        const out = M().outOf(ledger, S.decisions).map(String);
        const lost = M().lostOf(S.decisions);
        return { through, out, lost, last, keepsAll: through >= last && !out.length && !lost };
    }

    /** The share of cells an image must keep at the cut-off: under it, the quick pick excludes the image. The
     *  review's 70% to start; the person may set their own (kept with the review's page state, never a decision). */
    function lineOf(api, info) {
        const start = Number(info && info.image_out !== undefined ? info.image_out : 0.7);
        const v = Number(api.fold("cycles:line", start));
        return isFinite(v) && v > 0 && v < 1 ? v : start;
    }

    /** Sets that share, and redraws everything on the page that shows it. */
    function setLine(api, v) {
        api.setFold("cycles:line", Math.round(Math.max(0.01, Math.min(0.99, v)) * 100) / 100);
        const watchers = api.S.cycLine || new Set();
        Array.from(watchers).forEach((fn) => fn());
    }

    function onLine(api, fn) {
        if (!api.S.cycLine) api.S.cycLine = new Set();
        api.S.cycLine.add(fn);
        return () => api.S.cycLine.delete(fn);
    }

    /** Writes a setting as the decision: `exclude` when anything leaves, else `keep` (the choice says reviewed). */
    function write(api, f, patch) {
        const now = settingOf(api);
        const next = Object.assign({ through: now.through, out: now.out, lost: now.lost }, patch);
        const keepsAll = next.through >= now.last && !next.out.length && !next.lost;
        api.decide(f.id, { choice: keepsAll ? "keep" : "exclude", through: next.through,
            out: next.out.map(String).sort(), lost: next.lost });
    }

    /** What this setting alone keeps (the other findings' decisions are the footer's and the Summary's). */
    function alone(api, s) {
        const entry = { choice: s.keepsAll ? "keep" : "exclude", through: s.through, out: s.out, lost: s.lost };
        return M().impact(api.S.ledger, { [M().CYCLES]: entry }, false);
    }

    /** Each image's share of cells still present at the cycle kept through, from the panel. */
    function shares(info, through) {
        const cycles = info.cycles || [];
        const p = Math.max(0, cycles.findIndex((c) => c.index === through));
        return (info.images || []).map((img) => ({ image: String(img.image), n: img.n, v: img.kept[p] }));
    }

    // -- the decision ------------------------------------------------------------------------------------------

    function decision(api, f, opts) {
        const S = api.S, ledger = S.ledger, info = infoOf(ledger);
        const o = opts || {};
        const K = window.ScimapKit, U = window.ScimapUi;
        const cycles = (info && info.cycles) || [];
        const images = ((info && info.images) || []).map((i) => String(i.image));
        let line = lineOf(api, info);
        const markersOf = (c) => (Array.isArray(c.markers) ? c.markers : null);
        const known = cycles.length > 0 && cycles.every((c) => markersOf(c));

        const card = h("section.sm-qr-sec.sm-qr-dc.sm-qr-cyc-dc", { "data-sec": "decide" });
        const kicker = h("span.sm-qr-dc-kicker");
        const question = h("strong.sm-qr-dc-q");
        const use = h("button.sm-qr-choice.is-exclude", { type: "button", role: "radio",
            onclick: () => write(api, f, {}) }, icon("minus", "xs"), h("span", null, "Use this setting"));
        const keepAll = h("button.sm-qr-choice.is-keep", { type: "button", role: "radio",
            onclick: () => write(api, f, { through: settingOf(api).last, out: [], lost: false }) }, icon("check", "xs"), h("span", null, "Keep every cycle"));
        const group = h("div.sm-qr-choices", { role: "radiogroup", "aria-label": "Decision on " + f.title }, use, keepAll);

        // A: the cycles to retain, with the lost cells' switch under it.
        const number = h("input.sm-qr-num-input", { type: "number", min: cycles.length ? cycles[0].index : 1,
            max: cycles.length ? cycles[cycles.length - 1].index : 1, step: 1, "aria-label": "Cycles to retain" });
        const nudge = (by) => {
            const s = settingOf(api);
            const k = cycles.findIndex((c) => c.index === s.through);
            const next = cycles[Math.max(0, Math.min(cycles.length - 1, (k < 0 ? cycles.length - 1 : k) + by))];
            if (next && next.index !== s.through) write(api, f, { through: next.index });
        };
        const fewer = h("button", { type: "button", "aria-label": "One cycle fewer", "data-tooltip": "One cycle fewer", onclick: () => nudge(-1) }, icon("minus", "xs"));
        const more = h("button", { type: "button", "aria-label": "One cycle more", "data-tooltip": "One cycle more", onclick: () => nudge(1) }, icon("plus", "xs"));
        const stepperNode = h("div.sm-seg.sm-qr-num", null, fewer, number, more);
        number.addEventListener("change", () => {
            const v = Math.round(Number(number.value));
            const s = settingOf(api);
            const ok = cycles.find((c) => c.index === v);
            if (!ok) { number.value = String(s.through); return; }
            if (v !== s.through) write(api, f, { through: v });
        });
        const ofWords = h("span.sm-qr-cyc-of");
        const tHelp = h("span.sm-qr-cyc-help");
        const tick = K.checkbox({ label: "Exclude cells that did not survive all retained cycles",
            onChange: (on) => write(api, f, { lost: on }) });
        const lostHelp = h("span.sm-qr-cyc-help");
        const lostRow = h("div.sm-qr-cyc-tick", null, tick.node,
            h("span.sm-qr-cyc-tick-text", { onclick: () => write(api, f, { lost: !settingOf(api).lost }) },
                h("span.sm-qr-cyc-tick-title", null, "Exclude cells that did not survive all retained cycles"), lostHelp));
        const cyclesCard = h("div.sm-qr-cyc-ctl", null,
            h("label.sm-qr-cyc-ctl-label", null, "Cycles to retain"),
            h("div.sm-qr-cyc-row", null, stepperNode, ofWords), tHelp, lostRow);

        // B: the images to exclude, worst first at the chosen cycle.
        const field = U.field({ label: "Exclude images", onOpen: (anchor) => {
            const s = settingOf(api);
            const at = shares(info || {}, s.through).sort((a, b) => a.v - b.v);
            const longest = at.reduce((m, r) => Math.max(m, r.image.length), 0) + 6;
            // In columns once there are a few: hundreds of images stay a short list (owner, 2026-12-18).
            const columns = at.length < 6 ? 1 : longest <= 16 ? 3 : longest <= 30 ? 2 : 1;
            U.pickList(anchor, { title: "Exclude images", noun: "images", multiple: true, allowEmpty: true, value: s.out.slice(), columns,
                items: at.map((r) => ({ value: r.image, label: r.image + " · " + pct(r.v) })),
                onChange: (values) => write(api, f, { out: (values || []).map(String) }) });
        } });
        // The quick pick: every image under a share of its cells at the cut-off, the share the person's own.
        const lineInput = h("input.sm-qr-num-input", { type: "number", min: 1, max: 99, step: 1, "aria-label": "Share of cells, in percent" });
        lineInput.addEventListener("change", () => {
            const v = Number(lineInput.value);
            if (!isFinite(v) || v < 1 || v > 99) { lineInput.value = String(Math.round(line * 100)); return; }
            setLine(api, v / 100);
        });
        const lineBox = h("span.sm-seg.sm-qr-num.is-pct", null, lineInput, h("span.sm-qr-num-unit", null, "%"));
        const atCycle = h("span");
        const under = h("button.sm-btn.sm-btn-sm", { type: "button", onclick: () => {
            const s = settingOf(api);
            write(api, f, { out: shares(info || {}, s.through).filter((r) => r.v < line).map((r) => r.image) });
        } });
        const clear = h("button.sm-qr-link", { type: "button", onclick: () => write(api, f, { out: [] }) }, "Clear");
        const imagesCard = images.length < 2 ? null : h("div.sm-qr-cyc-ctl", null,
            h("span.sm-qr-cyc-ctl-label", null, "Exclude images"), field.node,
            h("div.sm-qr-cyc-under", null, h("span", null, "Images under"), lineBox, atCycle, under),
            h("span.sm-qr-cyc-help", null, "Drag the dashed line on the chart to set it there, or right-click the line to exclude the images under it."),
            h("span.sm-qr-cyc-help.sm-qr-cyc-links", null, clear));
        onLine(api, () => { if (card.isConnected) update(); });
        const controls = h("div.sm-qr-cyc-controls" + (imagesCard ? "" : ".is-one"), null, cyclesCard, imagesCard);

        // What the setting retains, counted from the ledger.
        const tiles = h("div.sm-qr-tiles.sm-qr-cyc-tiles");
        const tile = (label, value, of, sub, title) => h("div.sm-qr-tile", null, h("span.sm-qr-tile-label", null, label),
            h("strong.sm-qr-tile-value", null, value, of ? h("span.sm-qr-cyc-of-n", null, " " + of) : null),
            sub ? h("span.sm-qr-tile-sub", { title: title || null }, sub) : null);

        const suggestion = h("p.sm-qr-suggest");
        const other = f.other ? h("p.sm-qr-other", null, icon("search", "xs"), h("span", null, h("strong", null, "What else it could be: "), f.other)) : null;
        const warnings = ((info && info.warnings) || []).map((t) => h("p.sm-cycles-warn", { role: "note" }, icon("warning", "xs"), " ", t));
        const onward = o.next ? h("button.sm-qr-dc-next", { type: "button", onclick: () => api.go(o.next) },
            h("span", null, "Next: " + o.label(o.next)), icon("chevR", "xs")) : null;

        card.append(h("div.sm-qr-dc-main", null, h("div.sm-qr-dc-text", null, kicker, question), group),
            info ? controls : h("p.sm-qr-empty", null, "The cycle tables were not kept for this run: run Check quality again to see them."),
            info ? tiles : null,
            h("div.sm-qr-dc-details", null, suggestion, ...warnings, other, onward ? h("div.sm-qr-dc-foot", null, h("span.sm-spacer"), onward) : null));

        function update() {
            const s = settingOf(api);
            const c = M().choice(S.decisions, f);
            const by = (S.decisions[f.id] || {}).by === "suggestion" ? " · the suggestion" : "";
            card.dataset.state = c === "exclude" ? "out" : c === "keep" ? "kept" : "open";
            kicker.textContent = c === "exclude" ? "Decided: this setting" + by : c === "keep" ? "Decided: keep every cycle" + by : "Your decision";
            const imp = alone(api, s);
            const kept = images.length - s.out.length;
            question.textContent = c === null ? "Which cycles and images should the dataset keep?"
                : c === "keep" ? "Keep every cycle, image and cell."
                    : "Retain cycles 1–" + s.through + (images.length > 1 ? " in " + kept + " of " + images.length + " images" : "")
                        + ": " + n(imp.kept) + " cells (" + api.share(imp.kept, imp.n) + ").";
            use.classList.toggle("is-on", c === "exclude"); use.setAttribute("aria-checked", String(c === "exclude"));
            keepAll.classList.toggle("is-on", c === "keep"); keepAll.setAttribute("aria-checked", String(c === "keep"));
            if (!info) return;

            if (document.activeElement !== number) number.value = String(s.through);
            fewer.disabled = !cycles.length || s.through <= cycles[0].index;
            more.disabled = !cycles.length || s.through >= cycles[cycles.length - 1].index;
            ofWords.textContent = "of " + cycles.length + " · cycles " + (cycles.length ? cycles[0].index : 1) + "–" + s.through;
            const later = cycles.filter((cy) => cy.index > s.through);
            tHelp.textContent = !later.length ? "Every cycle kept: no marker is dropped."
                : known ? "Markers imaged after cycle " + s.through + " are dropped." : "Later cycles' markers are dropped.";
            tick.set(s.lost);
            // Counted from the ledger rows, as Apply counts: the cells the tick removes in the images kept.
            const lostCells = alone(api, { ...s, keepsAll: false, lost: false }).kept - alone(api, { ...s, keepsAll: false, lost: true }).kept;
            lostHelp.textContent = s.lost
                ? "A cell whose nucleus is gone before cycle " + s.through + " is removed: " + n(lostCells) + " " + (lostCells === 1 ? "cell" : "cells") + "."
                : "Off: every cell in the retained images stays" + (later.length ? "; markers after cycle " + s.through + " still go." : ".");
            line = lineOf(api, info);
            if (document.activeElement !== lineInput) lineInput.value = String(Math.round(line * 100));
            const underList = shares(info, s.through).filter((r) => r.v < line && !s.out.includes(r.image));
            atCycle.textContent = "at cycle " + s.through;
            under.textContent = underList.length ? "Exclude " + underList.length + " " + (underList.length === 1 ? "image" : "images") : "None to exclude";
            under.disabled = !underList.length;
            clear.hidden = !s.out.length;
            clear.hidden = !s.out.length;
            field.set(s.out.length ? (s.out.length === 1 ? s.out[0] : s.out.length + " excluded: " + s.out.join(", ")) : "No image excluded",
                s.out.length > 1 ? s.out.length : null);

            const dropped = imp.markers.dropped || [];
            tiles.textContent = "";
            tiles.append(...[
                images.length > 1 ? tile("Images retained", n(kept), "of " + images.length,
                    s.out.length ? s.out.length + " excluded" : "none excluded") : null,
                tile("Cycles retained", n(cycles.filter((cy) => cy.index <= s.through).length), "of " + cycles.length,
                    later.length ? "cycles " + later[0].index + "–" + later[later.length - 1].index + " dropped" : "all kept"),
                imp.markers.of ? tile("Markers retained", n(imp.markers.kept), "of " + imp.markers.of,
                    dropped.length ? "lost: " + dropped.join(", ") : "all kept", dropped.join(", ")) : null,
                tile("Cells retained", n(imp.kept), api.share(imp.kept, imp.n), "of " + n(imp.n) + " in the dataset"),
            ].filter(Boolean));

            suggestion.textContent = "";
            const sugKeep = f.suggest !== "exclude";
            const cyc = ledger.cycles || {};
            const what = sugKeep ? "keep every cycle" : "retain cycles through " + cyc.suggest_through
                + ((cyc.suggest_out || []).length ? " and exclude " + plural(cyc.suggest_out.length, "image") : "");
            const take = sugKeep ? { through: s.last, out: [], lost: false }
                : { through: Number(cyc.suggest_through), out: (cyc.suggest_out || []).map(String), lost: true };
            suggestion.append(icon("info", "xs"), h("span", null, h("strong", null, "Suggested: " + what + ". "), f.suggest_why || "",
                c ? null : " ", c ? null : h("button.sm-qr-link", { type: "button", onclick: () => write(api, f, take) }, "Use the suggestion")));
            if (onward) onward.hidden = !c;
        }
        update();
        return { node: card, update };
    }

    // -- the evidence ------------------------------------------------------------------------------------------

    function evidence(api, f) {
        const S = api.S, ledger = S.ledger, info = infoOf(ledger);
        const node = h("section.sm-qr-sec.sm-qr-cyc-ev", { "data-sec": "how" });
        if (!info || !(info.cycles || []).length) {
            node.append(h("h3.sm-qr-sec-title", null, "Cells still present, by cycle"),
                h("p.sm-qr-empty", null, "The cycle tables were not kept for this run."));
            return { node, update: () => {}, destroy: () => {} };
        }
        const cycles = info.cycles;
        const images = info.images || [];
        const last = cycles.length - 1;
        let line = lineOf(api, info);
        const known = cycles.every((c) => Array.isArray(c.markers));
        const local = { lineDrag: false, floor: null, through: null, dragging: false, lo: 0, hi: last, hover: null, cyc: null, find: "", all: false, q: "" };
        const W = 1100, H = 232, L = 44, R = 16, T = 22, B = 26;

        const said = h("span.sm-qr-cyc-said", { "aria-live": "polite" });
        const zoomSaid = h("span.sm-qr-cyc-zoom", { hidden: true });
        const head = h("div.sm-qr-cyc-head", null, h("h3.sm-qr-sec-title", null, "Cells still present, by cycle"),
            h("span.sm-qr-cyc-hint", null, (images.length > 1 ? "one line per image · drag the cut-off · click a line to exclude its image · drag the dashed line to set the share"
                : "drag the cut-off, or use the arrow keys") + (cycles.length > 12 ? " · ⌘ or Ctrl + scroll to zoom" : "")),
            h("span.sm-spacer"), said, zoomSaid);
        const chart = el("svg", { class: "sm-cycles-chart sm-qr-cyc-chart is-movable", viewBox: "0 0 " + W + " " + H, role: "slider",
            tabindex: "0", "aria-label": "Cycles to retain", "aria-valuemin": String(cycles[0].index), "aria-valuemax": String(cycles[last].index) });
        const tip = h("div.sm-cycles-tip", { hidden: true, "aria-hidden": "true" });
        const track = h("div.sm-qr-cyc-track", { role: "list", "aria-label": "Markers per cycle" });
        const card = h("div.sm-qr-cyc-card", { hidden: true, role: "tooltip" });
        const plot = h("div.sm-qr-cyc-plot", null, chart, track, tip, card);
        const find = known && cycles.length > 4 ? h("input.sm-input.sm-qr-cyc-find", { type: "search", placeholder: "Find a marker",
            "aria-label": "Find a marker", spellcheck: "false", autocomplete: "off" }) : null;
        const findSaid = h("span.sm-qr-cyc-help");
        if (find) find.addEventListener("input", () => { local.find = find.value.trim().toLowerCase(); draw(); });
        const trackFoot = h("div.sm-qr-cyc-trackfoot", null, find, findSaid,
            known ? null : h("span.sm-qr-cyc-help", null, "The channel names do not say which marker belongs to which cycle, so the markers are not shown here."));
        const names = h("div.sm-qr-cyc-names");
        node.append(head, plot, trackFoot, names);

        const through = () => (local.through !== null ? local.through : settingOf(api).through);
        const pos = () => Math.max(0, cycles.findIndex((c) => c.index === through()));
        const span = () => Math.max(1, local.hi - local.lo);
        const x = (i) => L + ((i - local.lo) / span()) * (W - L - R);
        const quantile = (sorted, q) => {
            if (!sorted.length) return 1;
            const p = (sorted.length - 1) * q, lo = Math.floor(p), hi = Math.ceil(p);
            return sorted[lo] + (sorted[hi] - sorted[lo]) * (p - lo);
        };

        function toggleOut(image) {
            const s = settingOf(api);
            const out = new Set(s.out);
            if (out.has(image)) out.delete(image); else out.add(image);
            write(api, f, { out: Array.from(out) });
        }

        // The cycle under a pointer, within the zoomed range.
        function cycleAt(event) {
            const box = chart.getBoundingClientRect();
            const sx = (event.clientX - box.left) * (W / box.width);
            const i = Math.round(local.lo + ((sx - L) / (W - L - R)) * span());
            return Math.max(0, Math.min(last, i));
        }
        let commitTimer = 0;
        function setThrough(i, settle) {
            local.through = cycles[i].index;
            draw();
            clearTimeout(commitTimer);
            const go = () => { const t = local.through; local.through = null; if (t !== settingOf(api).through) write(api, f, { through: t }); else draw(); };
            if (settle) go(); else commitTimer = setTimeout(go, 260);
        }
        chart.addEventListener("pointerdown", (e) => {
            if (e.target && e.target.classList && (e.target.classList.contains("sm-cycles-hit") || e.target.classList.contains("sm-qr-cyc-cut"))) return;
            e.preventDefault();   // a drag never selects the chart's text
            local.dragging = true;
            chart.setPointerCapture(e.pointerId);
            chart.classList.add("is-dragging");
            setThrough(cycleAt(e), false);
        });
        chart.addEventListener("pointermove", (e) => { if (local.dragging) { const i = cycleAt(e); if (cycles[i].index !== through()) setThrough(i, false); } });
        const release = () => { if (!local.dragging) return; local.dragging = false; chart.classList.remove("is-dragging"); if (local.through !== null) setThrough(pos(), true); };
        chart.addEventListener("pointerup", release);
        chart.addEventListener("pointercancel", release);
        chart.addEventListener("keydown", (e) => {
            const p = pos();
            let to = null;
            if (e.key === "ArrowLeft" || e.key === "ArrowDown") to = p - 1;
            else if (e.key === "ArrowRight" || e.key === "ArrowUp") to = p + 1;
            else if (e.key === "Home") to = 0;
            else if (e.key === "End") to = last;
            if (to === null) return;
            e.preventDefault();
            setThrough(Math.max(0, Math.min(last, to)), false);
        });
        // Many cycles: the wheel zooms the x-range around the pointer, and the marker track gains room as it does.
        chart.addEventListener("wheel", (e) => {
            if (cycles.length <= 12 || !(e.ctrlKey || e.metaKey)) return;
            e.preventDefault();
            const at = cycleAt(e);
            const width = Math.max(6, Math.min(last, Math.round(span() * (e.deltaY < 0 ? 0.8 : 1.25))));
            const left = Math.round(at - (at - local.lo) * (width / span()));
            local.lo = Math.max(0, Math.min(last - width, left));
            local.hi = Math.min(last, local.lo + width);
            local.zoomed = local.lo > 0 || local.hi < last;
            draw();
        }, { passive: false });

        function drawChart() {
            chart.textContent = "";
            let cutNode = null;
            const p = pos();
            const visible = images.filter((img) => img.kept);
            const lowest = Math.min(images.length >= 2 ? line : 1, ...visible.map((img) => Math.min(...img.kept)));
            // The scale holds still while the dashed line is dragged.
            const floor = local.lineDrag && local.floor !== null ? local.floor : Math.max(0, Math.min(0.8, Math.floor((lowest - 0.02) * 10) / 10));
            local.floor = floor;
            const y = (v) => T + (1 - (v - floor) / (1 - floor)) * (H - T - B);
            const clip = el("clipPath", { id: "sm-qr-cyc-clip" });
            clip.append(el("rect", { x: L, y: 0, width: W - L - R, height: H }));
            chart.append(clip);
            // The side that is dropped: shaded, so the cut-off reads as a boundary.
            if (p < local.hi) {
                const from = Math.max(L, x(Math.max(p, local.lo)));
                chart.append(el("rect", { class: "sm-qr-cyc-drop", x: from, y: T - 6, width: Math.max(0, W - R - from), height: H - T - B + 6 }));
                if (W - R - from > 70) chart.append(el("text", { class: "sm-qr-cyc-drop-label", x: (from + W - R) / 2, y: T + 8, "text-anchor": "middle" }, "dropped"));
            }
            [floor, (floor + 1) / 2, 1].forEach((v) => {
                chart.append(el("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), class: "sm-cycles-grid" }));
                chart.append(el("text", { x: L - 6, y: y(v) + 3, class: "sm-cycles-axis", "text-anchor": "end" }, pct(v)));
            });
            if (images.length >= 2) {
                // The share an image must keep: dragged up or down; a right-click excludes the images under it.
                chart.append(el("line", { x1: L, x2: W - R, y1: y(line), y2: y(line), class: "sm-cycles-share" + (local.lineDrag ? " is-moving" : "") }));
                chart.append(el("text", { x: L + 4, y: y(line) - 4, class: "sm-cycles-axis is-line" }, pct(line)));
                const cut = el("line", { x1: L, x2: W - R, y1: y(line), y2: y(line), class: "sm-qr-cyc-cut" });
                cutNode = cut;
                const valueAt = (e) => {
                    const box = chart.getBoundingClientRect();
                    const sy = (e.clientY - box.top) * (H / box.height);
                    const v = floor + (1 - (sy - T) / (H - T - B)) * (1 - floor);
                    return Math.round(Math.max(floor + 0.01, Math.min(0.99, v)) * 100) / 100;
                };
                cut.addEventListener("pointerdown", (e) => {
                    if (e.button !== 0) return;
                    e.preventDefault(); e.stopPropagation();
                    // A box still focused from typing would keep its old number: the line now says the share.
                    if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
                    local.lineDrag = true;
                    chart.setPointerCapture(e.pointerId);
                    const move = (ev) => { const v = valueAt(ev); if (v !== line) { line = v; drawChart(); drawNames(); } };
                    const up = () => {
                        chart.removeEventListener("pointermove", move);
                        chart.removeEventListener("pointerup", up);
                        chart.removeEventListener("pointercancel", up);
                        local.lineDrag = false;
                        setLine(api, line);
                    };
                    chart.addEventListener("pointermove", move);
                    chart.addEventListener("pointerup", up);
                    chart.addEventListener("pointercancel", up);
                });
                cut.addEventListener("contextmenu", (e) => {
                    e.preventDefault();
                    const s = settingOf(api);
                    const low = images.filter((img) => img.kept[p] < line).map((img) => String(img.image));
                    if (low.length) write(api, f, { out: Array.from(new Set(s.out.concat(low))) });
                });
                cut.addEventListener("pointermove", (e) => {
                    if (local.lineDrag) return;
                    const k = images.filter((img) => img.kept[p] < line).length;
                    showTip(e, pct(line) + " · drag to move · right-click to exclude the " + k + " " + (k === 1 ? "image" : "images") + " under it");
                });
                cut.addEventListener("pointerleave", () => { if (!local.lineDrag) hideTip(); });
            }
            const shown = local.hi - local.lo;
            const every = shown <= 14 ? 1 : shown <= 32 ? 5 : 10;
            cycles.forEach((c, i) => {
                if (i < local.lo || i > local.hi) return;
                if (i === local.lo || i === local.hi || i === p || c.index % every === 0) {
                    chart.append(el("text", { x: x(i), y: H - 8, class: "sm-cycles-axis" + (c.failed ? " is-failed" : "") + (i === p ? " is-chosen" : "")
                        + (i > p ? " is-dropped" : ""), "text-anchor": "middle" }, "C" + c.index));
                }
                if (c.failed) {
                    const mark = el("circle", { cx: x(i), cy: H - B + 4, r: 3, class: "sm-cycles-failed" });
                    mark.append(el("title", null, "Cycle " + c.index + " (" + c.stain + ") looks failed"));
                    chart.append(mark);
                }
            });
            const s = settingOf(api);
            const out = new Set(s.out);
            const points = (vals) => vals.map((v, i) => x(i).toFixed(1) + "," + y(v).toFixed(1)).join(" ");
            const layer = el("g", { "clip-path": "url(#sm-qr-cyc-clip)" });
            chart.append(layer);
            let lines = images;
            if (images.length > LINES) {
                const inside = images.filter((img) => !out.has(String(img.image)));
                const lo = [], mid = [], hi = [];
                cycles.forEach((c, i) => {
                    const v = inside.map((img) => img.kept[i]).sort((a, b) => a - b);
                    lo.push(quantile(v, 0.1)); mid.push(quantile(v, 0.5)); hi.push(quantile(v, 0.9));
                });
                layer.append(el("polygon", { class: "sm-cycles-band",
                    points: hi.map((v, i) => x(i).toFixed(1) + "," + y(v).toFixed(1)).concat(lo.map((v, i) => x(i).toFixed(1) + "," + y(v).toFixed(1)).reverse()).join(" ") }));
                layer.append(el("polyline", { class: "sm-cycles-median", points: points(mid) }));
                lines = images.filter((img) => img.kept[p] < line || out.has(String(img.image)) || String(img.image) === local.hover)
                    .sort((a, b) => a.kept[p] - b.kept[p]).slice(0, 10);
            }
            const hits = [];
            lines.forEach((img) => {
                const name = String(img.image);
                const state = (out.has(name) ? " is-out" : img.kept[p] < line ? " is-low" : "") + (local.hover === name ? " is-hover" : "");
                layer.append(el("polyline", { class: "sm-cycles-line" + state, points: points(img.kept) }));
                if (images.length < 2) return;
                const hit = el("polyline", { class: "sm-cycles-hit", points: points(img.kept) });
                hit.addEventListener("pointermove", (e) => showTip(e, name + " · " + pct(img.kept[pos()]) + " present at cycle " + through()
                    + (settingOf(api).out.includes(name) ? " · excluded: click to keep" : " · click to exclude"), name));
                hit.addEventListener("pointerleave", () => hideTip());
                hit.addEventListener("click", (e) => { e.stopPropagation(); hideTip(); toggleOut(name); });
                hits.push(hit);
            });
            hits.forEach((hit) => layer.append(hit));
            // The cut-off: the distribution's knob and grip, with the cycle named beside it.
            const cx = x(p);
            if (p >= local.lo && p <= local.hi) {
                // The share line's hit band above the images' lines, under the cut-off's knob.
                if (cutNode) chart.append(cutNode);
                chart.append(el("line", { class: "sm-qr-move-line" + (local.through !== null ? " is-moved" : ""), x1: cx, x2: cx, y1: T - 6, y2: H - B }),
                    el("rect", { class: "sm-qr-move-knob", x: cx - 7, y: T - 16, width: 14, height: 20, rx: 4 }),
                    el("line", { class: "sm-qr-move-grip", x1: cx - 2, x2: cx - 2, y1: T - 11, y2: T - 1 }),
                    el("line", { class: "sm-qr-move-grip", x1: cx + 2, x2: cx + 2, y1: T - 11, y2: T - 1 }));
                const right = cx < W - R - 130;
                chart.append(el("text", { class: "sm-qr-move-label", x: right ? cx + 12 : cx - 12, y: T - 2, "text-anchor": right ? "start" : "end" },
                    "Keep through C" + through()));
            }
            chart.setAttribute("aria-valuenow", String(through()));
            chart.setAttribute("aria-valuetext", "Keep through cycle " + through());
        }

        function showTip(e, text, image) {
            tip.textContent = text;
            tip.hidden = false;
            const box = plot.getBoundingClientRect();
            tip.style.left = Math.min(Math.max(0, e.clientX - box.left + 12), Math.max(0, box.width - 260)) + "px";
            tip.style.top = Math.max(0, e.clientY - box.top - 34) + "px";
            if (image !== undefined && local.hover !== image) { local.hover = image; drawChart(); }
        }
        function hideTip() { tip.hidden = true; if (local.hover !== null) { local.hover = null; drawChart(); } }

        // The markers of each cycle under its tick: names, a count, or a density mark, by the room a cycle has.
        function drawTrack() {
            track.textContent = "";
            card.hidden = true;
            if (!known) { track.hidden = true; return; }
            track.hidden = false;
            const width = plot.getBoundingClientRect().width || W;
            const per = ((W - L - R) / span()) * (width / W);
            const tier = per >= 84 ? "names" : per >= 26 ? "count" : "density";
            const most = Math.max(1, ...cycles.map((c) => c.markers.length));
            const p = pos();
            let found = 0;
            track.dataset.tier = tier;
            cycles.forEach((c, i) => {
                if (i < local.lo || i > local.hi) return;
                const dropped = i > p;
                const hit = local.find && c.markers.some((m) => m.toLowerCase().includes(local.find));
                if (hit) found += 1;
                // Centred on its tick, held inside the plot: the first and last cycles' names are never cut off.
                const colW = Math.max(4, per - 4);
                const left = Math.max(0, Math.min(width - colW, (x(i) / W) * width - colW / 2)).toFixed(1) + "px";
                const col = h("div.sm-qr-cyc-col" + (dropped ? ".is-dropped" : "") + (hit ? ".is-found" : "") + (local.cyc === i ? ".is-on" : ""),
                    { role: "listitem", tabindex: "0", style: { left, width: colW.toFixed(1) + "px", transform: "none" },
                        "aria-label": "Cycle " + c.index + ": " + (c.markers.length ? c.markers.join(", ") : "no markers") + (dropped ? " (dropped)" : "") });
                if (tier === "names") {
                    c.markers.slice(0, 3).forEach((m) => col.append(h("span.sm-qr-cyc-pill", { title: m }, m)));
                    if (c.markers.length > 3) col.append(h("span.sm-qr-cyc-more", null, "+" + (c.markers.length - 3)));
                } else if (tier === "count") {
                    col.append(h("span.sm-qr-cyc-count", null, String(c.markers.length)));
                } else {
                    col.append(h("span.sm-qr-cyc-density", { style: { height: (4 + 18 * c.markers.length / most).toFixed(1) + "px" } }));
                }
                const show = () => { local.cyc = i; showCard(c, i, col); };
                col.addEventListener("pointerenter", show);
                col.addEventListener("focus", show);
                col.addEventListener("pointerleave", () => { local.cyc = null; card.hidden = true; col.classList.remove("is-on"); });
                col.addEventListener("blur", () => { local.cyc = null; card.hidden = true; col.classList.remove("is-on"); });
                track.append(col);
            });
            findSaid.textContent = local.find ? (found ? "In " + plural(found, "cycle") : "No cycle has a marker by that name") : "";
            if (local.zoomed) {
                zoomSaid.hidden = false;
                zoomSaid.textContent = "";
                zoomSaid.append("Cycles " + cycles[local.lo].index + "–" + cycles[local.hi].index + " · ",
                    h("button.sm-qr-link", { type: "button", onclick: () => { local.lo = 0; local.hi = last; local.zoomed = false; draw(); } }, "Show all"));
            } else {
                zoomSaid.hidden = true;
            }
        }

        function showCard(c, i, col) {
            col.classList.add("is-on");
            const dropped = i > pos();
            const present = images.length ? images.reduce((s, img) => s + img.kept[i], 0) / images.length : 1;
            card.textContent = "";
            card.append(h("div.sm-qr-cyc-card-head", null, h("strong", null, "Cycle " + c.index),
                h("span.sm-qr-cyc-help", null, "nuclear stain " + c.stain), h("span.sm-spacer"),
                h("span.sm-qr-status" + (dropped ? ".is-out" : ".is-kept"), null, dropped ? "Dropped" : "Kept")),
            h("div.sm-qr-cyc-card-list", null, c.markers.length ? c.markers.map((m) => h("span.sm-qr-cyc-pill.is-full", null, m))
                : h("span.sm-qr-cyc-help", null, "No marker in this cycle.")),
            h("span.sm-qr-cyc-help", null, pct(present) + " of cells still present at this cycle"
                + (images.length > 1 ? ", the mean of " + images.length + " images" : "")));
            card.hidden = false;
            const box = plot.getBoundingClientRect(), at = col.getBoundingClientRect();
            card.style.left = Math.max(0, Math.min(box.width - 300, at.left - box.left + at.width / 2 - 150)) + "px";
            card.style.top = (at.bottom - box.top + 6) + "px";
        }

        // Every image by name (the names are how people know their samples), lowest first, each with its share at
        // the cut-off; dropped ones greyed in place, one click to drop or keep. Many images: three lines, dropped
        // first, with Show all and a search.
        function drawNames() {
            names.textContent = "";
            if (images.length < 2) return;
            const s = settingOf(api);
            const out = new Set(s.out);
            const at = shares(info, through()).sort((a, b) => a.v - b.v);
            const many = at.length > CLAMP;
            const q = local.q.toLowerCase();
            let list = q ? at.filter((r) => r.image.toLowerCase().includes(q)) : at;
            if (many) list = list.slice().sort((a, b) => (out.has(a.image) === out.has(b.image) ? a.v - b.v : out.has(a.image) ? -1 : 1));
            const headRow = h("div.sm-qr-cyc-names-head", null, h("strong", null, "Images at cycle " + through()),
                h("span.sm-qr-cyc-names-n", null, h("span.is-kept", null, "Kept " + n(at.length - out.size)), " · ",
                    h("span.is-dropped", null, "Dropped " + n(out.size))),
                h("span.sm-qr-cyc-hint", null, "lowest first · % of cells still present · click a name to drop or keep it"));
            if (many) {
                const search = h("input.sm-input.sm-qr-cyc-find", { type: "search", placeholder: "Find an image", value: local.q,
                    "aria-label": "Find an image", spellcheck: "false", autocomplete: "off" });
                search.addEventListener("input", () => { local.q = search.value; const at2 = search.selectionStart; drawNames(); const again = names.querySelector("input"); if (again) { again.focus(); again.setSelectionRange(at2, at2); } });
                headRow.append(h("span.sm-spacer"), search);
            }
            const chips = h("div.sm-qr-cyc-chips" + (many && !local.all && !q ? ".is-clamped" : ""), { role: "list" },
                list.map((r) => {
                    const gone = out.has(r.image);
                    return h("button.sm-qr-cyc-chip" + (gone ? ".is-dropped" : r.v < line ? ".is-low" : ""), { type: "button", role: "listitem",
                        "aria-pressed": String(gone), title: r.image + " · " + pct(r.v) + " of its cells present at cycle " + through()
                            + (gone ? " · dropped: click to keep" : " · kept: click to drop"),
                        onclick: () => toggleOut(r.image) },
                    h("span.sm-qr-cyc-chip-name", null, r.image), h("span.sm-qr-cyc-chip-pct", null, pct(r.v)));
                }));
            names.append(headRow, chips);
            if (!list.length) names.append(h("p.sm-qr-empty", null, "No image matches."));
            if (many && !q) {
                names.append(h("button.sm-qr-link.sm-qr-cyc-all", { type: "button", onclick: () => { local.all = !local.all; drawNames(); } },
                    local.all ? "Show fewer" : "Show all " + n(at.length)));
            } else if (q) {
                names.append(h("span.sm-qr-cyc-help", null, list.length + " of " + n(at.length) + " match"));
            }
        }

        onLine(api, () => { if (node.isConnected && !local.lineDrag) { line = lineOf(api, info); draw(); } });
        function draw() {
            drawChart();
            drawTrack();
            drawNames();
            const s = settingOf(api);
            said.textContent = local.through !== null ? "Release to keep through cycle " + local.through : "";
            if (!s) said.textContent = "";
        }
        const watch = typeof ResizeObserver === "function" ? new ResizeObserver(() => drawTrack()) : null;
        if (watch) watch.observe(plot);
        draw();
        return { node, update: () => { if (local.through === null) draw(); }, destroy: () => { if (watch) watch.disconnect(); clearTimeout(commitTimer); } };
    }

    return { decision, evidence, settingOf, EXPLAIN };
})();
