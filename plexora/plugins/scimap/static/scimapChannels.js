// SCIMAP notebook: the image's channels, inside the viewer, top left (scimapEmbed.js, scimapQcMap.js, scimapTissue.js).
//
// Built as the main viewer's channel list is (client/src/js/views/viewerSidebar.js), its markup and class names
// reused, so the two read and work the same:
//
// - Closed, a glass bar: a chip per channel shown (its colour and name, × to hide it; past MAX_CHIPS the rest fold
//   into "+n") and "⌄". Open, the panel takes the bar's place.
// - The panel: a search, the shared contrast bar (`.channel-contrast`, over the list, as the viewer's), then one
//   `.channel-slot` row per channel of the image, the shown ones first: the eye, the colour (ColorSwatchPicker, the
//   viewer's picker), the marker and, on the row the contrast bar edits, the "Selected" pill.
// - A click on a row selects it (a channel not shown is shown), a second click on the selected row hides it and a
//   third shows it again (the viewer's rule); the eye shows or hides. The contrast bar is the
//   viewer's slider: a log scale from 1, the two ends typed or dragged, each box as wide as its number, and a reset.
//
// A channel hidden and shown again keeps its colour and contrast. A colour or a window is a repaint of the tiles on
// screen (scimapTissue.js), so the image follows the handles as they move.
//
// ScimapChannels.create({ onChange(list) }) -> { root, set(frame, list), hide(), destroy(), list }
// `list`: [{ name, color, lo, hi, visible }] (lo/hi null: the channel's own window).
window.ScimapChannels = (function () {
    "use strict";

    const MAX_CHIPS = 4;
    const COLORS = ["#3d7bff", "#22e07a", "#ff4d4d", "#ffd23d", "#e64dff", "#2de2e6", "#ff9b3d", "#ffffff"];
    const SVG = {
        x: '<path d="M6 6l12 12M18 6 6 18"/>',
        chevD: '<path d="m6 9 6 6 6-6"/>',
        chevU: '<path d="m6 15 6-6 6 6"/>',
        search: '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>',
        eye: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
        eyeOff: '<path d="M3 3l18 18M10.6 5.1A10.8 10.8 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4.1M6.6 6.6C3.8 8.4 2 12 2 12s3.6 7 10 7c1.9 0 3.5-.5 4.9-1.3"/>',
        // The viewer's "Clear: the full range" (an eraser).
        clear: '<path d="m16 3 5 5-10 10H6l-3-3Z"/><path d="M11 18h10"/><path d="m9 10 5 5"/>',
    };

    function h(tag, attrs, ...children) {
        const [name, ...classes] = tag.split(".");
        const node = document.createElement(name);
        if (classes.length) node.className = classes.join(" ");
        Object.entries(attrs || {}).forEach(([k, v]) => {
            if (v === null || v === undefined || v === false) return;
            if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
            else if (k === "style" && typeof v === "object") Object.assign(node.style, v);
            else if (k === "hidden") node.hidden = Boolean(v);
            else if (k === "value") node.value = String(v);
            else node.setAttribute(k, v === true ? "" : String(v));
        });
        children.flat().forEach((c) => { if (c !== null && c !== undefined && c !== false) node.append(c); });
        return node;
    }

    function icon(name, size, extra) {
        const s = size || 14;
        const span = document.createElement("span");
        span.className = "sm-chan-icon" + (extra ? " " + extra : "");
        span.setAttribute("aria-hidden", "true");
        span.innerHTML = '<svg width="' + s + '" height="' + s + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            + 'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + SVG[name] + "</svg>";
        return span;
    }

    // A class of a classic script: a global name, never a property of `window`.
    const Swatch = () => (typeof ColorSwatchPicker === "function" ? ColorSwatchPicker : window.ColorSwatchPicker);  // eslint-disable-line no-undef

    function create(options) {
        const o = options || {};
        let frame = null;
        let list = [];
        const kept = new Map();   // a channel hidden: its colour and contrast, for when it is shown again
        let selected = null;      // the shown channel the contrast bar edits
        let panel = null;
        let listNode = null;
        let searchNode = null;
        let contrastNode = null;
        let pickers = [];
        let chipPickers = [];
        let slider = null;
        let frameReq = 0;
        let query = "";

        const chips = h("div.sm-chan-chips");
        const more = h("button.sm-chan-btn", { type: "button", "aria-label": "Channels", "aria-expanded": "false",
                                                "data-tip": "Channels, colours and contrast" }, icon("chevD", 15));
        const bar = h("div.sm-chan-bar.sm-glass", null, chips, h("span.sm-chan-rule"), more);
        const root = h("div.sm-chan", { role: "group", "aria-label": "Image channels", hidden: true }, bar);

        function emit(live) {
            if (live) {
                cancelAnimationFrame(frameReq);
                frameReq = requestAnimationFrame(() => o.onChange && o.onChange(list.map((c) => ({ ...c }))));
            } else if (o.onChange) {
                o.onChange(list.map((c) => ({ ...c })));
            }
        }

        function windowOf(name) {
            const w = (frame && frame.windows && frame.windows[name]) || null;
            return w || { qmin: 0, qmax: 1, lo: 0, hi: 1 };
        }

        function nextColor() {
            const used = new Set(list.map((c) => c.color));
            return COLORS.find((x) => !used.has(x)) || COLORS[list.length % COLORS.length];
        }

        function show(name) {
            if (list.some((c) => c.name === name)) return;
            const was = kept.get(name);
            list = list.concat([Object.assign({ name, color: nextColor(), lo: null, hi: null }, was || {}, { visible: true })]);
        }

        function hide(name) {
            const c = list.find((x) => x.name === name);
            if (c) kept.set(name, { color: c.color, lo: c.lo, hi: c.hi });
            list = list.filter((x) => x.name !== name);
        }

        /** The selected channel, else the first shown: what the contrast bar edits. */
        function current() {
            return list.find((c) => c.name === selected) || list[0] || null;
        }

        // -- closed: the bar -------------------------------------------------------------------------------------

        function paintBar() {
            chipPickers.forEach((p) => p.destroy && p.destroy());
            chipPickers = [];
            chips.textContent = "";
            const S = Swatch();
            list.slice(0, MAX_CHIPS).forEach((c) => {
                // The chip's dot is the channel's colour picker (the main viewer's ColorSwatchPicker, as in the panel).
                const dot = h("span.sm-chan-chipcolor", { "data-tip": c.name + ": colour" });
                if (S) {
                    chipPickers.push(new S(dot, { value: c.color, onChange: (hex) => {
                        c.color = hex;
                        emit(false);
                        if (panel) paintPanel();
                    } }));
                } else {
                    dot.append(h("span.sm-chan-dot", { style: { background: c.color } }));
                }
                chips.append(h("span.sm-chan-chip", null, dot,
                    h("button.sm-chan-chipname", { type: "button", "data-tip": c.name + ": contrast and channels",
                        onclick: (e) => { e.stopPropagation(); openPanel(c.name); } },
                    h("span.sm-chan-name", null, c.name)),
                    h("button.sm-chan-x", { type: "button", "aria-label": "Hide " + c.name, "data-tip": "Hide",
                        onclick: (e) => { e.stopPropagation(); hide(c.name); emit(false); paintBar(); } }, icon("x", 12))));
            });
            if (list.length > MAX_CHIPS) {
                chips.append(h("button.sm-chan-more", { type: "button", onclick: (e) => { e.stopPropagation(); openPanel(); },
                                                        "data-tip": list.slice(MAX_CHIPS).map((c) => c.name).join(", ") },
                               "+" + (list.length - MAX_CHIPS)));
            }
            if (!list.length) chips.append(h("button.sm-chan-empty", { type: "button", onclick: (e) => { e.stopPropagation(); openPanel(null, true); } },
                                             "Show a channel"));
        }

        // -- open: the contrast bar over the list, a row per channel ---------------------------------------------

        /** The viewer's contrast bar: the selected channel's window, typed or dragged, and Clear. */
        function paintContrast() {
            if (!contrastNode) return;
            if (slider && slider.destroy) slider.destroy();
            slider = null;
            contrastNode.textContent = "";
            const c = current();
            contrastNode.classList.toggle("is-empty", !c);
            const range = h("div.slider-auto-row.channel-contrast-range");
            const clear = h("button.channel-contrast-icon.channel-contrast-clear", { type: "button", title: "Clear: the full range",
                "aria-label": "Clear: the full range", disabled: c ? null : true,
                onclick: () => { if (!c) return; c.lo = null; c.hi = null; emit(false); paintContrast(); } }, icon("clear", 13));
            contrastNode.append(h("div.sm-chan-contrast-line", null, range, clear));
            if (!c || !window.PlexoraSlider) return;
            const w = windowOf(c.name);
            // The viewer's bounds (contrastBounds): a log scale needs a floor of 1.
            const min = Math.max(w.qmin, 1), max = Math.max(w.qmax, 2, min + 1);
            const lo = c.lo === null || c.lo === undefined ? w.lo : c.lo;
            const hi = c.hi === null || c.hi === undefined ? w.hi : c.hi;
            slider = new window.PlexoraSlider(null, {
                mode: "range", scale: "log", min, max, step: 1,
                low: Math.max(lo, min), high: Math.max(hi, min),
                decimals: 0, integer: true, format: (value) => String(Math.round(value)),
                ariaLabels: [c.name + ": contrast window minimum", c.name + ": contrast window maximum"],
                // Each box as wide as its number, so the track takes the rest of the bar (the viewer's).
                fitFields: { low: 4, high: 5 },
                // A repaint of the tiles on screen, no request: the image follows the handles.
                onInput: ([a, b]) => { c.lo = a; c.hi = b; emit(true); },
                onChange: ([a, b]) => { c.lo = a; c.hi = b; emit(false); },
            });
            // The handles and the window between them in the channel's own colour.
            slider.el.style.setProperty("--plx-slider-accent", c.color);
            range.append(slider.el);
        }

        function dropPickers() {
            pickers.forEach((p) => p.destroy && p.destroy());
            pickers = [];
        }

        function paintList() {
            if (!listNode) return;
            dropPickers();
            listNode.textContent = "";
            const q = query.trim().toLowerCase();
            const shown = new Map(list.map((c) => [c.name, c]));
            const names = (frame && frame.channels) || [];
            const active = current();
            // The shown channels first, in the order they were shown; then the rest, in the image's order.
            const ordered = list.map((c) => c.name).filter((n) => names.includes(n)).concat(names.filter((n) => !shown.has(n)));
            const hits = ordered.filter((n) => !q || n.toLowerCase().includes(q));
            hits.forEach((name) => {
                const c = shown.get(name);
                const isSel = Boolean(c) && active === c;
                const row = h("div.channel-slot" + (c ? "" : ".is-disabled") + (isSel ? ".is-selected" : ""), {
                    role: "option", "aria-selected": String(isSel), tabindex: "0",
                    onclick: (e) => {
                        if (e.target.closest(".channel-slot-eye, .color-swatch-mount")) return;
                        // A second click on the selected row turns it off, a third on again (the viewer's rule).
                        if (isSel) { hide(name); selected = name; emit(false); paintPanel(); paintBar(); return; }
                        // A row selects its channel for the contrast bar; one not shown is shown.
                        if (!c) { show(name); emit(false); }
                        selected = name;
                        paintPanel();
                    },
                    onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.currentTarget.click(); } },
                });
                row.style.setProperty("--slot-color", c ? c.color : "transparent");
                const eye = h("button.channel-slot-eye", { type: "button", "aria-pressed": String(Boolean(c)),
                    "aria-label": (c ? "Hide " : "Show ") + name, title: c ? "Hide" : "Show",
                    onclick: () => {
                        if (c) hide(name); else { show(name); selected = name; }
                        emit(false);
                        paintPanel();
                    } }, icon("eye", 13, "channel-eye-on"), icon("eyeOff", 13, "channel-eye-off"));
                const colour = h("div");
                const S = Swatch();
                if (S) {
                    const picker = new S(colour, { value: c ? c.color : COLORS[0], onChange: (hex) => {
                        // A colour picked for a channel not shown shows it, in that colour.
                        if (!c) { show(name); list[list.length - 1].color = hex; selected = name; emit(false); paintPanel(); return; }
                        c.color = hex;
                        row.style.setProperty("--slot-color", hex);
                        emit(false);
                        paintBar();
                        if (active === c) paintContrast();
                    } });
                    pickers.push(picker);
                }
                row.append(h("div.channel-slot-top", null, eye, colour, h("span.channel-slot-name", { title: name }, name),
                    h("div.channel-slot-actions", null, h("span.channel-slot-badge", null, "Selected"))));
                listNode.append(row);
            });
            if (!hits.length) listNode.append(h("div.sm-chan-none", null, "No channel matches"));
        }

        function paintPanel() {
            paintContrast();
            paintList();
        }

        function outside(e) {
            if (!panel || root.contains(e.target)) return;
            if (e.target.closest && e.target.closest(".color-swatch-popover")) return;
            closePanel();
        }

        function onKey(e) {
            if (e.key !== "Escape" || !panel) return;
            if (document.querySelector(".color-swatch-popover:not([hidden])")) return;
            e.stopPropagation();
            closePanel();
            more.focus();
        }

        function openPanel(name, focusSearch) {
            if (name) selected = name;
            if (!panel) {
                searchNode = h("input.sm-chan-search", { type: "search", placeholder: "Search markers…", "aria-label": "Search markers",
                    spellcheck: "false", autocomplete: "off", value: query });
                searchNode.addEventListener("input", () => { query = searchNode.value; paintList(); });
                searchNode.addEventListener("keydown", (e) => {
                    if (e.key !== "Enter") return;
                    const q = query.trim().toLowerCase();
                    const first = ((frame && frame.channels) || []).find((n) => n.toLowerCase().includes(q));
                    if (first) { show(first); selected = first; emit(false); paintPanel(); }
                });
                contrastNode = h("div.channel-contrast");
                listNode = h("div.sm-chan-list", { role: "listbox", "aria-label": "Channels" });
                // Under the bar, which stays where it is: the arrow that opened the panel closes it, under the pointer.
                panel = h("div.sm-chan-panel.sm-glass.is-active", { role: "dialog", "aria-label": "Channels" },
                    h("label.sm-chan-find", null, icon("search", 14), searchNode), contrastNode, listNode);
                bar.classList.add("is-active");
                root.append(panel);
                document.addEventListener("pointerdown", outside, true);
                // On the document: a click repaints the list, and the focus it had goes with the old row.
                document.addEventListener("keydown", onKey, true);
            }
            paintPanel();
            more.setAttribute("aria-expanded", "true");
            const row = listNode.querySelector(".is-selected");
            if (row && row.scrollIntoView) row.scrollIntoView({ block: "nearest" });
            if (focusSearch) searchNode.focus();
        }

        function closePanel() {
            dropPickers();
            if (slider && slider.destroy) slider.destroy();
            slider = null;
            if (panel) panel.remove();
            panel = listNode = searchNode = contrastNode = null;
            bar.classList.remove("is-active");
            more.setAttribute("aria-expanded", "false");
            document.removeEventListener("pointerdown", outside, true);
            document.removeEventListener("keydown", onKey, true);
            paintBar();
        }

        more.addEventListener("click", (e) => { e.stopPropagation(); if (panel) closePanel(); else openPanel(); });
        // The map's own handlers stay off the bar and the panel: a press here is not a pan or a lasso, a key typed
        // in the search is not a map shortcut.
        ["pointerdown", "wheel", "dblclick", "keydown"].forEach((type) => root.addEventListener(type, (e) => e.stopPropagation()));

        return {
            root,
            set(f, channels) {
                const switched = f !== frame;
                frame = f;
                // A channel kept but not drawn (an earlier page's `visible: false`) is a hidden one here.
                list = [];
                (channels || []).forEach((c) => {
                    if (c.visible === false) kept.set(c.name, { color: c.color, lo: c.lo, hi: c.hi });
                    else list.push({ ...c, visible: true });
                });
                root.hidden = !frame || frame.kind === "brightfield";
                // An open panel stays as the person has it (their own change is what came back), unless the image
                // under it changed.
                if (!panel) paintBar();
                else if (switched) paintPanel();
            },
            hide() { closePanel(); root.hidden = true; },
            destroy() {
                closePanel();
                chipPickers.forEach((p) => p.destroy && p.destroy());
                cancelAnimationFrame(frameReq);
                root.remove();
            },
            get list() { return list.map((c) => ({ ...c })); },
        };
    }

    return { create, MAX_CHIPS };
})();
