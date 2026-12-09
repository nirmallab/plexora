// SCIMAP notebook: the image's channels, as a small floating cluster on the map (scimapEmbed.js, scimapTissue.js).
//
// One chip per channel shown (its colour and name; at most MAX_CHIPS, the rest folded into "+n"), and "+" for the
// searchable list of every channel the image has. A chip opens its own card: colour, the contrast window over the
// channel's range (the server's tile range, `frame.windows`), shown or hidden, take away. A colour or a window is
// a repaint of the tiles on screen (scimapTissue.js), so the window follows the handles as they move.
//
// The cluster is glass (`.sm-glass`): nearly clear over the tissue until the pointer or the keyboard is on it.
//
// ScimapChannels.create({ onChange(list) }) -> { root, set(frame, list), hide(), destroy() }
// `list`: [{ name, color, lo, hi, visible }] (lo/hi null: the channel's own window).
window.ScimapChannels = (function () {
    "use strict";

    const MAX_CHIPS = 6;
    const COLORS = ["#3d7bff", "#22e07a", "#ff4d4d", "#ffd23d", "#e64dff", "#2de2e6", "#ff9b3d", "#ffffff"];

    function h(tag, attrs, ...children) {
        const [name, ...classes] = tag.split(".");
        const node = document.createElement(name);
        if (classes.length) node.className = classes.join(" ");
        Object.entries(attrs || {}).forEach(([k, v]) => {
            if (v === null || v === undefined || v === false) return;
            if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
            else if (k === "style" && typeof v === "object") Object.assign(node.style, v);
            else if (k === "hidden") node.hidden = Boolean(v);
            else node.setAttribute(k, v === true ? "" : String(v));
        });
        children.flat().forEach((c) => { if (c !== null && c !== undefined && c !== false) node.append(c); });
        return node;
    }

    function fmt(v) {
        const a = Math.abs(v);
        if (a >= 1000) return Math.round(v).toLocaleString("en-US");
        if (a >= 10) return v.toFixed(0);
        if (a >= 1) return v.toFixed(1);
        return v.toPrecision(2);
    }

    function create(options) {
        const o = options || {};
        let frame = null;
        let list = [];
        let open = null;          // the name whose card is open
        let card = null;
        let slider = null;
        let swatch = null;
        let frameReq = 0;

        const chips = h("div.sm-chan-chips");
        const add = h("button.sm-chan-add", { type: "button", "aria-label": "Add or take away channels",
                                              "data-tip": "Channels" }, "+");
        const root = h("div.sm-chan.sm-glass", { role: "group", "aria-label": "Image channels", hidden: true },
                       chips, add);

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

        function paint() {
            chips.textContent = "";
            const shown = list.slice(0, MAX_CHIPS);
            shown.forEach((c) => {
                const chip = h("button.sm-chan-chip" + (c.visible === false ? ".is-off" : "") + (open === c.name ? ".is-open" : ""),
                    { type: "button", "aria-expanded": String(open === c.name), "data-tip": c.name,
                      onclick: (e) => { e.stopPropagation(); toggleCard(c.name); } },
                    h("span.sm-chan-dot", { style: { background: c.color } }), h("span.sm-chan-name", null, c.name));
                chips.append(chip);
            });
            if (list.length > MAX_CHIPS) {
                chips.append(h("button.sm-chan-chip.is-more", { type: "button", onclick: (e) => pickChannels(e.currentTarget),
                                                                "data-tip": list.slice(MAX_CHIPS).map((c) => c.name).join(", ") },
                               "+" + (list.length - MAX_CHIPS)));
            }
            root.classList.toggle("is-active", Boolean(open));
        }

        function closeCard() {
            if (swatch && swatch.destroy) swatch.destroy();
            if (slider && slider.destroy) slider.destroy();
            swatch = null;
            slider = null;
            if (card) card.remove();
            card = null;
            open = null;
            document.removeEventListener("pointerdown", outside, true);
            paint();
        }

        function outside(e) {
            if (card && !card.contains(e.target) && !root.contains(e.target)
                && !(e.target.closest && e.target.closest(".color-swatch-popover"))) closeCard();
        }

        function toggleCard(name) {
            if (open === name) { closeCard(); return; }
            closeCard();
            const c = list.find((x) => x.name === name);
            if (!c) return;
            open = name;
            const w = windowOf(name);
            const lo = c.lo === null || c.lo === undefined ? w.lo : c.lo;
            const hi = c.hi === null || c.hi === undefined ? w.hi : c.hi;
            const readout = h("span.sm-chan-readout", null, fmt(lo) + " – " + fmt(hi));
            const mount = h("span.sm-chan-swatch");
            const eye = h("button.sm-chan-ib", { type: "button", "aria-pressed": String(c.visible !== false),
                "data-tip": c.visible === false ? "Show" : "Hide",
                onclick: () => { c.visible = c.visible === false; emit(false); closeCard(); toggleCard(name); } },
            c.visible === false ? "Show" : "Hide");
            const drop = h("button.sm-chan-ib", { type: "button", "data-tip": "Take this channel away",
                onclick: () => { list = list.filter((x) => x.name !== name); closeCard(); emit(false); } }, "Remove");
            const reset = h("button.sm-chan-link", { type: "button",
                onclick: () => { c.lo = null; c.hi = null; emit(false); closeCard(); toggleCard(name); } }, "Reset");
            const track = h("div.sm-chan-range");
            card = h("div.sm-chan-card.sm-glass.is-active", { role: "dialog", "aria-label": name },
                h("div.sm-chan-head", null, mount, h("strong", null, name), eye, drop),
                h("div.sm-chan-row", null, h("span.sm-chan-label", null, "Contrast"), readout, reset),
                track);
            ["pointerdown", "wheel", "dblclick"].forEach((type) => card.addEventListener(type, (e) => e.stopPropagation()));
            root.after(card);
            // A class of a classic script: a global name, never a property of `window`.
            const Swatch = typeof ColorSwatchPicker === "function" ? ColorSwatchPicker : window.ColorSwatchPicker;  // eslint-disable-line no-undef
            if (Swatch) {
                swatch = new Swatch(mount, { value: c.color, title: name + " color",
                    onChange: (hex) => { c.color = hex; emit(false); paint(); } });
            }
            const span = Math.max(1e-9, w.qmax - w.qmin);
            if (window.PlexoraSlider) {
                slider = new window.PlexoraSlider(null, {
                    mode: "range", min: w.qmin, max: w.qmax, step: span / 400, low: lo, high: hi, minGap: span / 400,
                    fields: false, ariaLabels: ["Darkest shown", "Brightest shown"],
                    // A repaint of the tiles on screen, no request: the image follows the handles.
                    onInput: ([a, b]) => { c.lo = a; c.hi = b; readout.textContent = fmt(a) + " – " + fmt(b); emit(true); },
                    onChange: ([a, b]) => { c.lo = a; c.hi = b; emit(false); },
                });
                track.append(slider.el);
            }
            document.addEventListener("pointerdown", outside, true);
            paint();
        }

        function pickChannels(anchor) {
            const U = window.ScimapUi;
            if (!U || !frame) return;
            U.pickList(anchor, {
                title: "Channels", noun: "channels", multiple: true, allowEmpty: true, search: true,
                items: frame.channels || [], value: list.map((c) => c.name),
                onChange: (values) => {
                    const keep = new Map(list.map((c) => [c.name, c]));
                    const used = new Set(list.map((c) => c.color));
                    list = (values || []).map((name) => keep.get(name) || {
                        name, color: COLORS.find((x) => !used.has(x) && used.add(x)) || COLORS[0],
                        lo: null, hi: null, visible: true });
                    closeCard();
                    emit(false);
                },
            });
        }
        add.addEventListener("click", (e) => { e.stopPropagation(); pickChannels(e.currentTarget); });
        // The map's own handlers stay off the cluster: a press here is not a pan or a lasso.
        ["pointerdown", "wheel", "dblclick"].forEach((type) => root.addEventListener(type, (e) => e.stopPropagation()));

        return {
            root,
            set(f, channels) {
                frame = f;
                list = (channels || []).map((c) => ({ ...c }));
                root.hidden = !frame || frame.kind === "brightfield";
                if (open && !list.some((c) => c.name === open)) closeCard();
                paint();
            },
            hide() { closeCard(); root.hidden = true; },
            destroy() { closeCard(); cancelAnimationFrame(frameReq); root.remove(); },
            get list() { return list.map((c) => ({ ...c })); },
        };
    }

    return { create, MAX_CHIPS };
})();
